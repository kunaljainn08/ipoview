// IPOView note relay (Cloudflare Worker). Holds no key in the page: the dashboard sends the figures IPOView has read
// and checked; this relay asks a free model for a draft analyst note and returns it with every number it could not
// trace back to those figures. Free only: Cloudflare Workers AI (free daily allocation, hard limit, never billed on
// the Workers Free plan), then Google Gemini's free tier if a key is set. Limits per visitor and per day.

const MODELS = ["@cf/google/gemma-4-26b-a4b-it", "@cf/zai-org/glm-4.7-flash"];

const SYSTEM = `You are an equity research analyst writing a short IPO note for Indian retail investors.
Write ONLY from the FACTS given. Never add a number, name, date or claim that is not in the FACTS. If something is not in
the FACTS, leave it out. Amounts are in Indian rupees crore, written like ₹3,891.96 cr. Plain, direct English.
Format exactly:
Line 1: the view in at most 170 characters, starting with "Apply:", "Avoid:" or "Neutral:", with the main reason.
Then a blank line and 3 or 4 short paragraphs: what the company does and how the latest year went; positives;
concerns; what decides the outcome (valuation, demand, what to watch). Under 220 words in total. No headings, no bullets.
This is a draft for the analyst to edit, not advice.`;

const json = (o, status, cors) => new Response(JSON.stringify(o), { status, headers: { "content-type": "application/json", ...cors } });

// every number in the draft should appear in the facts (same digits, ignoring commas and trailing zeros)
function untraced(note, facts) {
  const norm = (x) => x.replace(/,/g, "").replace(/(\.\d*?)0+$/, "$1").replace(/\.$/, "");
  const have = new Set((facts.match(/\d[\d,]*(?:\.\d+)?/g) || []).map(norm));
  const out = [];
  for (const m of note.match(/\d[\d,]*(?:\.\d+)?/g) || []) {
    const n = norm(m);
    if (n.length < 2 || /^(19|20)\d\d$/.test(n) || have.has(n)) continue;  // single digits and years are fine
    if (!out.includes(m)) out.push(m);
  }
  return out;
}

async function count(env, key, limit) {
  if (!env.LIMITS) return true;
  const n = parseInt((await env.LIMITS.get(key)) || "0", 10);
  if (n >= limit) return false;
  await env.LIMITS.put(key, String(n + 1), { expirationTtl: 90000 });
  return true;
}

async function workersAI(env, messages) {
  for (const model of (env.MODELS ? env.MODELS.split(",") : MODELS)) {
    try {
      // thinking off: with it on, these models can spend the whole token budget reasoning and return no text
      const r = await env.AI.run(model.trim(), { messages, max_tokens: 900, temperature: 0.2, chat_template_kwargs: { enable_thinking: false } });
      const text = typeof r === "string" ? r : r.response || (r.choices && r.choices[0] && r.choices[0].message && r.choices[0].message.content) || "";
      if (text.trim()) return { text: text.trim(), provider: "Cloudflare Workers AI", model: model.trim() };
    } catch (e) { /* next model (quota used up, model unavailable) */ }
  }
  return null;
}

async function gemini(env, messages) {
  if (!env.GEMINI_API_KEY) return null;
  const model = env.GEMINI_MODEL || "gemini-flash-latest";
  const r = await fetch(`https://generativelanguage.googleapis.com/v1beta/models/${model}:generateContent`, {
    method: "POST", headers: { "content-type": "application/json", "x-goog-api-key": env.GEMINI_API_KEY },
    body: JSON.stringify({ systemInstruction: { parts: [{ text: messages[0].content }] }, contents: [{ role: "user", parts: [{ text: messages[1].content }] }],
      generationConfig: { temperature: 0.2, maxOutputTokens: 700 } }) });
  if (!r.ok) return null;
  const j = await r.json();
  const text = (((j.candidates || [])[0] || {}).content || {}).parts?.map((p) => p.text || "").join("") || "";
  return text.trim() ? { text: text.trim(), provider: "Google Gemini (free tier)", model } : null;
}

// ---- anchor letters: the AI reads names and investor types from the page images; the dashboard keeps its own
// checked numbers and only takes a name where the AI's share count for that row matches the verified one ----
// Qwen reads wrapped multi-line table rows far better than Gemma (tested on 12 real letters); both are on the Workers Free plan
const VISION_MODELS = ["@cf/qwen/qwen3.8-27b", "@cf/google/gemma-4-26b-a4b-it"];

const ANCHOR_PROMPT = `These are pages of an Indian IPO anchor investor allocation letter. Find the table of anchor investors
(serial number, name of anchor investor or scheme, number of equity shares allocated, amount). Transcribe EVERY investor row
in order, across all pages. A name often wraps over two to four lines inside one table row: join those lines into the full
name, exactly as printed (keep spellings, "A/C", "LTD", punctuation). Ignore totals, headers, stamps and watermarks.
If a second table lists only the mutual fund schemes, do not repeat its rows; instead set mf true on those investors.
For each investor also give type, one of:
"mf" Indian mutual fund scheme or SIF; "ins" insurance company (life or general, including ULIP funds);
"fpi" foreign portfolio investor or foreign fund, including ODI accounts and offshore VCC/PCC/SPC funds;
"sov" sovereign wealth fund, central bank, government pension fund or multilateral body;
"aif" Indian alternative investment fund (AIF), venture or trust fund registered in India;
"oth" companies, NBFCs, brokers, family offices and anything else.
Reply with one JSON object per line and nothing else:
{"sr":1,"name":"...","shares":123456,"type":"mf"}`;

function anchorRows(text) {
  const rows = [];
  // one object per line, a JSON array, or objects spread over several lines: take every flat {...}
  for (const m of String(text || "").match(/\{[^{}]*\}/g) || []) {
    try {
      const o = JSON.parse(m);
      const sh = parseInt(String(o.shares).replace(/[^\d]/g, ""), 10);
      if (o.name && sh > 0) rows.push({ sr: o.sr, name: String(o.name).replace(/\s+/g, " ").trim().slice(0, 200), shares: sh, type: ["mf", "ins", "fpi", "sov", "aif", "oth"].includes(o.type) ? o.type : null, mf: o.mf === true });
    } catch (e) { /* skip a broken line */ }
  }
  return rows;
}

async function anchorAsk(env, model, images) {
  const content = [{ type: "text", text: ANCHOR_PROMPT }, ...images.map((u) => ({ type: "image_url", image_url: { url: u } }))];
  const r = await env.AI.run(model, { messages: [{ role: "user", content }], max_tokens: 6000, temperature: 0, chat_template_kwargs: { enable_thinking: false } });
  const text = typeof r === "string" ? r : r.response || (r.choices && r.choices[0] && r.choices[0].message && r.choices[0].message.content) || "";
  const rows = anchorRows(text);
  if (!rows.length) throw new Error("no rows: " + (text ? String(text).slice(0, 300) : JSON.stringify(r).slice(0, 300)));
  return rows;
}

// all pages in one call; if that fails, page by page (one bad page shouldn't lose the rest)
async function anchorRead(env, images) {
  const errs = [];
  for (const model of (env.VISION_MODELS ? env.VISION_MODELS.split(",") : VISION_MODELS).map((m) => m.trim())) {
    try { const rows = await anchorAsk(env, model, images); if (rows.length) return { rows, model }; errs.push("no rows"); }
    catch (e) { errs.push(String(e && e.message || e).slice(0, 200)); }
    if (images.length > 1) {
      const rows = []; let pages = 0;
      for (const img of images) {
        try { const r = await anchorAsk(env, model, [img]); if (r.length) { rows.push(...r); pages++; } }
        catch (e) { errs.push(String(e && e.message || e).slice(0, 200)); }
      }
      if (rows.length) return { rows, model, pages, of: images.length };
    }
  }
  return { error: true, detail: errs.slice(0, 4) };
}

// ---- the report check: a second reader for the figures IPOView took from an offer document. The page sends the text of a page and
// the names of the figures, never IPOView's own values; the comparison is made in the browser. Only for the site's owner: it needs the
// passcode kept in the CHECK_PASS secret. The day's use is counted in Cloudflare's own unit and stops short of the free allowance ----
const CHECK_MODEL = "@cf/google/gemma-4-26b-a4b-it";
const CHECK_BASE = `You copy figures from one page of an Indian offer document. The page text has one table row per line; the text keeps its place across the line, so a figure belongs to the column heading that stands above it, and a long heading can run over several lines. The order of the columns differs from page to page, and the newest period often comes first, so find each asked column by its heading, never by its letter. Dates in headings: 31.03.2026, March 31, 2026, Fiscal 2026 and FY 2026 all mean "year ended March 31, 2026"; June 30 or September 30 is the part-year. In a sentence such as "10%, 20% and 30% for Fiscal 2026, 2025 and 2024, respectively" the figures and the periods go in the same order.
For every numbered row of the QUESTION find the matching line and copy the figure of each asked column exactly as printed, with commas, decimals and brackets. A number in a "Note" column is not a figure. Row names can differ slightly from the page. If the page compares several companies, take the figures of the company named in the question. Never calculate, convert, round or guess: if a figure is not printed on the page, write NA.
`;
const CHECK_TABLE = `You copy table lines from one page of an Indian offer document. The page text keeps its place across the line: a figure belongs to the
column heading above it, and a heading often runs over several lines, which you join into one.
The QUESTION names a company and numbered rows. Find the table lines that match them. Write first the period headings of ALL the company's columns of that table
from left to right, also half-years and quarters, each with its full date or year, separated by " | ". Then write for each row ALL its figures in the same
order, exactly as printed, with commas, decimals and brackets, as many figures as headings. Leave out "Note", "Unit" and "Particulars" columns and the columns of
other companies. A dash is written -. If the figures stand in a sentence ("10%, 20% and 30% for Fiscal 2026, 2025 and 2024, respectively"), the headings are its
periods in the order of the sentence. Row names can differ slightly from the page. Never calculate or guess: if a row is not printed, write NA after its number.
If some rows stand in another table with other headings, write a new H line before them. Answer only like this:
H: three months ended June 30, 2026 | March 31, 2026 | March 31, 2025
1: 1,234.50 | (67.80) | 5.00
2: NA`;
const CHECK_ONE = CHECK_BASE + `Answer with one line for each row and nothing else, like this:
1: A=1,234.50 | B=(67.80) | C=NA`;
const CHECK_TWO = CHECK_BASE + `Work slowly. For each row write three lines and nothing else:
HEADINGS: the period headings of that table, from left to right
LINE: the complete printed line
then the answer, like this:
1: A=1,234.50 | B=(67.80) | C=NA`;
const CHECK_WORDS = `You compare an analyst's NOTE with the FACTS of the same report. Find only sentences of the NOTE that say something the FACTS contradict: a different
number for the same thing, a rise called a fall, cheaper called dearer. A number rounded in the NOTE is right. Something the FACTS do not mention is not a contradiction.
For each one write a line: the wrong words copied from the NOTE || what the FACTS say. If there is none, write only OK.`;

async function samePass(a, b) {
  const h = async (x) => new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(String(x))));
  const [x, y] = await Promise.all([h(a), h(b)]);
  let d = 0; for (let i = 0; i < x.length; i++) d |= x[i] ^ y[i];
  return d === 0;
}
async function checkPages(request, env, cors) {
  let body;
  try { body = await request.json(); } catch (e) { return json({ error: "Bad request" }, 400, cors); }
  if (!env.CHECK_PASS || !env.LIMITS) return json({ code: "off", error: "The AI check has no passcode yet: add the CHECK_PASS secret to the relay on Cloudflare." }, 503, cors);
  const day = new Date().toISOString().slice(0, 10), ip = request.headers.get("cf-connecting-ip") || "unknown", bad = `cbad:${day}:${ip}`;
  const tries = parseInt((await env.LIMITS.get(bad)) || "0", 10);
  if (tries >= 10) return json({ code: "pass", error: "Too many wrong passcodes today. Try again tomorrow." }, 429, cors);
  if (!(await samePass(body.pass || "", env.CHECK_PASS))) {
    await env.LIMITS.put(bad, String(tries + 1), { expirationTtl: 90000 });
    return json({ code: "pass", error: "That passcode isn\u2019t right." }, 401, cors);
  }
  const cap = parseInt(env.CHECK_NEURONS || "9000", 10), key = `cneu:${day}`;
  const before = parseFloat((await env.LIMITS.get(key)) || "0");
  const pages = (Array.isArray(body.pages) ? body.pages : []).slice(0, 8).map((q) => ({ text: String(q.text || "").slice(0, 25000), ask: String(q.ask || "").slice(0, 6000), table: q.table === true })).filter((q) => q.text && q.ask);
  if (body.hello) return json({ ok: true, left: Math.max(0, Math.round(cap - before)), cap }, 200, cors);
  if (!pages.length) return json({ error: "Nothing to check." }, 400, cors);
  let used = 0, full = before >= cap;
  const sys = body.mode === "words" ? CHECK_WORDS : body.mode === "two" ? CHECK_TWO : CHECK_ONE;
  const a = await Promise.all(pages.map(async (q) => {
    if (full) return null;
    try {
      const user = body.mode === "words" ? `FACTS:\n${q.text}\n\nNOTE:\n${q.ask}` : `PAGE TEXT:\n${q.text}\n\nQUESTION:\n${q.ask}`;
      const r = await env.AI.run(CHECK_MODEL, { messages: [{ role: "system", content: q.table && body.mode !== "words" ? CHECK_TABLE : sys }, { role: "user", content: user }], max_tokens: body.mode === "two" ? 2500 : 1500, temperature: 0, chat_template_kwargs: { enable_thinking: false } });
      used += (r && r.usage && r.usage.neurons) || Math.ceil((q.text.length + q.ask.length) / 2.5 * 0.0091 + 20);
      return r.response || (r.choices && r.choices[0] && r.choices[0].message && r.choices[0].message.content) || null;
    } catch (e) { if (/4006|allocation|neurons/i.test(String(e && e.message))) full = true; return null; }
  }));
  if (used) await env.LIMITS.put(key, String(Math.round(before + used)), { expirationTtl: 90000 });
  return json({ a, used: Math.round(used), left: full ? 0 : Math.max(0, Math.round(cap - before - used)), full }, 200, cors);
}

// ---- live IPO data straight from NSE on Cloudflare's schedule (GitHub's scheduler skips runs): the same reading as
// scripts/fetch_ipo_live.py, saved in KV and served at /live; anchor letters from NSE's "Anchor Allocation Report" at /anchors/ ----
const NSE = "https://www.nseindia.com", NREF = NSE + "/market-data/all-upcoming-issues-ipo";
const UA = { "user-agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36", "accept-language": "en-US,en;q=0.9" };
const fnum = (x) => { const v = parseFloat(String(x ?? "").replace(/,/g, "")); return Number.isFinite(v) ? v : null; };
const band = (s) => { const n = (String(s || "").match(/\d+(?:\.\d+)?/g) || []).map(Number); return n.length ? { lo: n[0], hi: n[n.length - 1] } : null; };
const MON = { Jan: 1, Feb: 2, Mar: 3, Apr: 4, May: 5, Jun: 6, Jul: 7, Aug: 8, Sep: 9, Oct: 10, Nov: 11, Dec: 12 };
const ndate = (s) => { const m = String(s || "").trim().match(/^(\d{1,2})-([A-Za-z]{3})-(\d{4})$/); return m && MON[m[2]] ? `${m[3]}-${String(MON[m[2]]).padStart(2, "0")}-${m[1].padStart(2, "0")}` : null; };
const CATS = [["qib", /^Qualified Institutional Buyers/i], ["bnii", /^Non Institutional Investors\s*\(Bid amount of more than Ten Lakh/i],
  ["snii", /^Non Institutional Investors\s*\(Bid amount of more than Two Lakh/i], ["nii", /^Non Institutional Investors\s*$/i],
  ["retail", /^(?:Retail Individual Investors|Individual Investors)/i], ["emp", /^Employees?\b/i], ["sh", /^Shareholders?\b/i], ["total", /^Total\b/i]];
function subscription(rows) {
  const out = {};
  for (const r of rows) {
    const name = String(r.category || "").trim();
    let times = fnum(r.noOfTotalMeant ?? r.noOfTime);
    const offered = fnum(r.noOfShareOffered ?? r.noOfSharesOffered), bid = fnum(r.noOfSharesBid ?? r.noOfsharesBid);
    if (times == null && offered && bid != null) times = bid / offered;
    // SME issues: NSE lists bids by category but leaves the shares reserved at 0 (and leaves out individual investors), so
    // the category "times" read 0.00; those are dropped and the overall figure comes from the issue row instead
    if (!(offered > 0)) times = null;
    for (const [k, rx] of CATS) if (!(k in out) && rx.test(name) && times != null) { out[k] = Math.round(times * 100) / 100; break; }
  }
  return out;
}
function nowIST() { return new Date(Date.now() + 5.5 * 3600e3).toISOString().slice(0, 16) + "+05:30"; }
async function nseSession() {
  for (const page of [NREF, NSE + "/"]) {
    try {
      const r = await fetch(page, { headers: { ...UA, accept: "text/html" } });
      const ck = (r.headers.getSetCookie ? r.headers.getSetCookie() : [r.headers.get("set-cookie") || ""]).map((c) => c.split(";")[0]).filter(Boolean).join("; ");
      if (r.ok) return ck;
    } catch (e) { /* next page */ }
  }
  return "";
}
async function nget(path, cookie, as = "json") {
  const r = await fetch(path.startsWith("http") ? path : NSE + path, { headers: { ...UA, accept: as === "json" ? "application/json" : "*/*", referer: NREF, cookie } });
  if (!r.ok) throw new Error("HTTP " + r.status);
  return as === "json" ? r.json() : new Uint8Array(await r.arrayBuffer());
}
// the first PDF (or spreadsheet) in a zip, read from its central directory
async function unzipFirst(b) {
  const dv = new DataView(b.buffer, b.byteOffset, b.byteLength);
  let e = -1;
  for (let i = b.length - 22; i >= Math.max(0, b.length - 66000); i--) if (dv.getUint32(i, true) === 0x06054b50) { e = i; break; }
  if (e < 0) return null;
  const n = dv.getUint16(e + 10, true); let p = dv.getUint32(e + 16, true); const files = [];
  for (let k = 0; k < n && p + 46 <= b.length; k++) {
    if (dv.getUint32(p, true) !== 0x02014b50) break;
    const method = dv.getUint16(p + 10, true), csize = dv.getUint32(p + 20, true), usize = dv.getUint32(p + 24, true);
    const nl = dv.getUint16(p + 28, true), xl = dv.getUint16(p + 30, true), cl = dv.getUint16(p + 32, true), off = dv.getUint32(p + 42, true);
    const name = new TextDecoder().decode(b.subarray(p + 46, p + 46 + nl));
    if (/\.(pdf|xlsx?|csv)$/i.test(name)) files.push({ name, method, csize, usize, off });
    p += 46 + nl + xl + cl;
  }
  files.sort((x, y) => (/\.pdf$/i.test(x.name) ? 0 : 1) - (/\.pdf$/i.test(y.name) ? 0 : 1) || y.usize - x.usize);
  const f = files[0];
  if (!f || f.usize > 20e6) return null;
  const start = f.off + 30 + dv.getUint16(f.off + 26, true) + dv.getUint16(f.off + 28, true);
  const raw = b.subarray(start, start + f.csize);
  let data = raw;
  if (f.method === 8) data = new Uint8Array(await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream("deflate-raw"))).arrayBuffer());
  else if (f.method !== 0) return null;
  return { data, ext: f.name.split(".").pop().toLowerCase() };
}
async function refreshLive(env) {
  if (!env.LIMITS) return;
  const cookie = await nseSession();
  const issues = [];
  for (const [status, path] of [["open", "/api/ipo-current-issue"], ["upcoming", "/api/all-upcoming-issues?category=ipo"]]) {
    let rows = [];
    try { rows = await nget(path, cookie); } catch (e) { continue; }
    for (const r of Array.isArray(rows) ? rows : []) {
      if (!r.symbol) continue;
      const it = { sym: r.symbol, name: r.companyName, series: r.series, type: r.issueType, open: ndate(r.issueStartDate), close: ndate(r.issueEndDate), band: band(r.issuePrice), status };
      if (status === "open") {
        try {
          const j = await nget("/api/ipo-active-category?symbol=" + encodeURIComponent(r.symbol), cookie);
          it.sub = subscription((j.dataList || []).filter((x) => x.srNo !== "Sr.No.")); it.subAt = nowIST();
          it.subSrc = j.dataList ? "NSE, bids on NSE and BSE combined" : "NSE";
        } catch (e) { /* totals below */ }
        if (!it.sub || it.sub.total == null) { const t = fnum(r.noOfTotalMeantcons) ?? fnum(r.noOfTime); if (t != null) (it.sub = it.sub || {}).total = Math.round(t * 100) / 100; }
      }
      issues.push(it);
    }
  }
  if (!issues.length) return;   // NSE refused this time: keep the last good copy
  // lot size from NSE's IPO page, read once per issue and kept (the RHP leaves it to the price band advertisement)
  const lots = JSON.parse((await env.LIMITS.get("lots")) || "{}");
  let dn = 0;
  for (const it of issues) {
    if (lots[it.sym]) { it.lot = lots[it.sym]; continue; }
    if (dn >= 3) continue;
    dn++;
    try {
      const d = await nget(`/api/ipo-detail?symbol=${encodeURIComponent(it.sym)}&series=${String(it.series || "").toUpperCase() === "SME" ? "SME" : "EQ"}`, cookie);
      const rows = (d.issueInfo || {}).dataList || [];
      const L = rows.find((x) => /lot size|bid lot|market lot|minimum bid (?:quantity|lot)|min\.? bid/i.test(String(x.title || "")));
      const n = L ? fnum((String(L.value || "").match(/[\d,]+/) || [])[0]) : null;
      if (n && n > 0 && n < 1e6) { lots[it.sym] = n; it.lot = n; }
      else await env.LIMITS.put("raw:detail:" + it.sym, JSON.stringify(rows.map((x) => [x.title, String(x.value || "").slice(0, 80)])).slice(0, 6000), { expirationTtl: 86400 });
    } catch (e) { /* next run */ }
  }
  if (dn) { const keep = new Set(issues.map((i) => i.sym)); for (const k of Object.keys(lots)) if (!keep.has(k)) delete lots[k]; await env.LIMITS.put("lots", JSON.stringify(lots)); }
  // anchor letters: once each, at most two new ones a run
  const man = JSON.parse((await env.LIMITS.get("anchor:index")) || "{}");
  let fetched = 0;
  for (const it of issues) {
    if (man[it.sym]) { it.anchor = man[it.sym].file; continue; }
    if (fetched >= 2) continue;
    try {
      const d = await nget(`/api/ipo-detail?symbol=${encodeURIComponent(it.sym)}&series=${String(it.series || "").toUpperCase() === "SME" ? "SME" : "EQ"}`, cookie);
      const hit = ((d.issueInfo || {}).dataList || []).filter((x) => /anchor\s+allocation/i.test(String(x.title || "")) && /^https?:\/\//.test(String(x.value || ""))).pop();
      if (!hit) continue;
      fetched++;
      const b = await nget(hit.value, cookie, "bin");
      const got = b[0] === 0x25 && b[1] === 0x50 && b[2] === 0x44 && b[3] === 0x46 ? { data: b, ext: "pdf" } : await unzipFirst(b);
      if (!got || got.data.length > 20e6) continue;
      const file = `${it.sym}.${got.ext}`;
      await env.LIMITS.put("anchorfile:" + file, got.data, { expirationTtl: 60 * 86400 });
      man[it.sym] = { file, name: it.name, src: hit.value, fetched: nowIST(), bytes: got.data.length };
      it.anchor = file;
    } catch (e) { /* try again next run */ }
  }
  const cut = new Date(Date.now() - 60 * 86400e3).toISOString().slice(0, 10);
  for (const k of Object.keys(man)) if (String(man[k].fetched || "") < cut) delete man[k];
  if (fetched) await env.LIMITS.put("anchor:index", JSON.stringify(man));
  await env.LIMITS.put("live", JSON.stringify({ checked: nowIST(), source: "NSE public IPO pages (Cloudflare, every 15 min)", issues }));
}

export default {
  async scheduled(event, env, ctx) { ctx.waitUntil(refreshLive(env)); },
  async fetch(request, env) {
    const origin = request.headers.get("origin") || "";
    const allowed = (env.ALLOW_ORIGIN || "https://kunaljainn08.github.io").split(",").map((s) => s.trim());
    const ok = allowed.includes(origin);
    const cors = ok ? { "access-control-allow-origin": origin, "access-control-allow-methods": "POST, OPTIONS", "access-control-allow-headers": "content-type", vary: "origin" } : {};
    if (request.method === "OPTIONS") return new Response(null, { status: ok ? 204 : 403, headers: cors });
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/health") return json({ ok: true, ai: !!env.AI, gemini: !!env.GEMINI_API_KEY, limits: !!env.LIMITS, check: !!env.CHECK_PASS }, 200, cors);
    // public exchange data for the website: the live IPO list and the stored anchor letters
    const pub = { "access-control-allow-origin": ok ? origin : "*", "cache-control": "no-store" };
    if (request.method === "GET" && url.pathname === "/live") return new Response((env.LIMITS && (await env.LIMITS.get("live"))) || "{}", { headers: { "content-type": "application/json", ...pub } });
    if (request.method === "GET" && url.pathname === "/anchors/index.json") return new Response((env.LIMITS && (await env.LIMITS.get("anchor:index"))) || "{}", { headers: { "content-type": "application/json", ...pub } });
    if (request.method === "GET" && url.pathname.startsWith("/anchors/")) {
      const f = decodeURIComponent(url.pathname.slice(9));
      const b = /^[A-Z0-9&_-]+\.(pdf|xlsx?|csv)$/i.test(f) && env.LIMITS ? await env.LIMITS.get("anchorfile:" + f, "arrayBuffer") : null;
      return b ? new Response(b, { headers: { "content-type": f.endsWith(".pdf") ? "application/pdf" : "application/octet-stream", ...pub } }) : new Response("Not found", { status: 404, headers: pub });
    }
    if (!ok) return json({ error: "This relay only answers the IPOView website." }, 403, cors);
    if (request.method === "POST" && url.pathname === "/anchor") {
      let body;
      try { body = await request.json(); } catch (e) { return json({ error: "Bad request" }, 400, cors); }
      const images = (Array.isArray(body.images) ? body.images : []).filter((u) => typeof u === "string" && /^data:image\/(?:jpeg|png|webp);base64,/.test(u) && u.length < 900000).slice(0, 12);
      if (!images.length) return json({ error: "No page images sent." }, 400, cors);
      const day = new Date().toISOString().slice(0, 10);
      const ip = request.headers.get("cf-connecting-ip") || "unknown";
      if (!(await count(env, `aip:${day}:${ip}`, parseInt(env.ANCHOR_PER_VISITOR || "10", 10))))
        return json({ error: "You\u2019ve used today\u2019s free AI anchor checks. Try again tomorrow." }, 429, cors);
      if (!(await count(env, `aall:${day}`, parseInt(env.ANCHOR_PER_DAY || "100", 10))))
        return json({ error: "Today\u2019s free AI anchor checks for the site are used up. Try again tomorrow." }, 429, cors);
      const out = await anchorRead(env, images);
      if (out.error) return json({ error: "The free AI couldn\u2019t read this letter right now. Try again later.", detail: out.detail }, 503, cors);
      return json(out, 200, cors);
    }
    if (request.method === "POST" && url.pathname === "/check") return checkPages(request, env, cors);
    if (request.method !== "POST" || url.pathname !== "/note") return json({ error: "Not found" }, 404, cors);

    let body;
    try { body = await request.json(); } catch (e) { return json({ error: "Bad request" }, 400, cors); }
    const facts = String(body.facts || "").slice(0, 12000);
    if (facts.length < 200) return json({ error: "Not enough figures to write a note. Load the RHP first." }, 400, cors);

    const day = new Date().toISOString().slice(0, 10);
    const ip = request.headers.get("cf-connecting-ip") || "unknown";
    if (!(await count(env, `ip:${day}:${ip}`, parseInt(env.PER_VISITOR || "5", 10))))
      return json({ error: "You’ve used today’s free AI drafts. Try again tomorrow." }, 429, cors);
    if (!(await count(env, `all:${day}`, parseInt(env.PER_DAY || "60", 10))))
      return json({ error: "Today’s free AI drafts for the site are used up. Try again tomorrow." }, 429, cors);

    const messages = [{ role: "system", content: SYSTEM }, { role: "user", content: "FACTS:\n" + facts + "\n\nWrite the note." }];
    const out = (await workersAI(env, messages)) || (await gemini(env, messages));
    if (!out) return json({ error: "The free AI services are busy or out of today’s allowance. Try again later." }, 503, cors);
    return json({ note: out.text, provider: out.provider, model: out.model, untraced: untraced(out.text, facts) }, 200, cors);
  },
};
