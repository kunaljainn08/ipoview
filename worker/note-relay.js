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

export default {
  async fetch(request, env) {
    const origin = request.headers.get("origin") || "";
    const allowed = (env.ALLOW_ORIGIN || "https://kunaljainn08.github.io").split(",").map((s) => s.trim());
    const ok = allowed.includes(origin);
    const cors = ok ? { "access-control-allow-origin": origin, "access-control-allow-methods": "POST, OPTIONS", "access-control-allow-headers": "content-type", vary: "origin" } : {};
    if (request.method === "OPTIONS") return new Response(null, { status: ok ? 204 : 403, headers: cors });
    const url = new URL(request.url);
    if (request.method === "GET" && url.pathname === "/health") return json({ ok: true, ai: !!env.AI, gemini: !!env.GEMINI_API_KEY, limits: !!env.LIMITS }, 200, cors);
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
