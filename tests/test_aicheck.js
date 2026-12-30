// node tests/test_aicheck.js: the answers of the AI check are read the way the page reads them
const fs = require("fs"), path = require("path"), assert = require("assert");
const h = fs.readFileSync(path.join(__dirname, "..", "index.html"), "utf8");
const cut = (a, b) => h.slice(h.indexOf(a), h.indexOf(b, h.indexOf(a)));
const code = cut("const aiNum=", "const AIU=") + cut("const aiPer=", "const aiTab=") + cut("function aiParse(", "/* ---- running it");
const { aiParse, aiHead, aiNum } = new Function(code + ";return {aiParse,aiHead,aiNum}")();
const q = (l) => ({ table: true, _r: [{ l, v: { FY26: 1, FY25: 1, "Q1 FY27": 1 } }] });
const H = "H: Three months ended June 30, 2026 | March 31, 2026 | Fiscal 2025\n";
const read = (l, t) => aiParse(q(l), H + t)[0];
assert.deepStrictEqual(read("Revenue", "1: 5.1 | (6.2) | 7"), { FY26: "(6.2)", FY25: "7", "Q1 FY27": "5.1" });
assert.deepStrictEqual(read("Top 5, % of revenue", "1: 210 | 32.9 | 300 | 49.3 | 400 | 49.5"), { FY26: "49.3", FY25: "49.5", "Q1 FY27": "32.9" });
assert.deepStrictEqual(read("Top 5, %", "1: 67.1%, 68.6%, and 63.9%"), { FY26: "68.6%", FY25: "63.9%", "Q1 FY27": "67.1%" });
assert.strictEqual(read("Revenue", "1: 5.1 | 6.2").FY26, undefined, "a line short of a column is no answer");
assert.deepStrictEqual(["30.09.2026", "H1 FY27", "2025-26", "FY2024"].map(aiHead), ["2026-9", "2026-9", "2026-3", "2024-3"]);
assert.strictEqual(aiNum("16.2%, 23.0%"), null); assert.strictEqual(aiNum("(1,234.50)"), -1234.5); assert.strictEqual(aiNum("26,01,600"), 2601600);
// the relay: only the site, only with the passcode, and not past the day's allowance
(async () => {
  const w = (await import("data:text/javascript;base64," + Buffer.from(fs.readFileSync(path.join(__dirname, "..", "worker", "note-relay.js"))).toString("base64"))).default;
  const kv = new Map(); let calls = 0;
  const env = { CHECK_PASS: "right-one", LIMITS: { get: async (k) => kv.get(k) ?? null, put: async (k, v) => { kv.set(k, v); } }, AI: { run: async () => { calls++; return { usage: { neurons: 20 }, response: "1: A=5" }; } } };
  const go = async (b, o = "https://kunaljainn08.github.io", e = env) => (await w.fetch(new Request("https://x/check", { method: "POST", headers: { origin: o, "cf-connecting-ip": "1.1.1.1" }, body: JSON.stringify(b) }), e)).status;
  const pages = [{ text: "t", ask: "q" }];
  assert.strictEqual(await go({ pass: "right-one", pages }, "https://other.example"), 403); assert.strictEqual(await go({ pass: "no", pages }), 401);
  assert.strictEqual(await go({ pages }, undefined, { ...env, CHECK_PASS: undefined }), 503); assert.strictEqual(calls, 0);
  assert.strictEqual(await go({ pass: "right-one", pages }), 200); assert.strictEqual(calls, 1);
  kv.set([...kv.keys()].find((k) => k.startsWith("cneu")), "9001"); await go({ pass: "right-one", pages }); assert.strictEqual(calls, 1);
  console.log("AI check: answers and relay OK");
})().catch((e) => { console.error(e); process.exit(1); });
