#!/usr/bin/env python3
"""
Saved reports, the backup file and the score record, used the way a visitor uses them.

    python3 tests/check_saved.py FOLDER_WITH_RHP_PDFS

Needs Playwright and two of the RHPs named in tests/facts.json (lalbaba.pdf and supreet.pdf); see check_facts.py, which also opens the saved
copy of every document and compares it with the first report. Run it before publishing any change to index.html: every line must say OK.
"""
import hashlib, json, os, re, sys, tempfile, time

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_facts import ROOT, served  # noqa: E402

# the saved text of a document was made by these functions. When one of them changes, saved reports must be read from their PDF again: raise
# READER in index.html by one and write the new number and fingerprint here
READER = {1: "c47de27b153720be"}
DOC = "window.__ev&&window.__ev('!!D&&SV.done&&SV.ready&&!!SV.at&&!!BENCH')"
STATE = r"""(()=>{const A=analyse(),R=rating(A,score(A));return JSON.stringify({co:W.company,offer:W.offer,lo:W.priceLow,pulse:W.pulse,view:W.view,years:W.years,peers:W.peers.map(p=>({...p,resId:0})),res:(W.results||[]).map(r=>[r.name,r.sym,r.price]),
stars:starred().map(r=>r.n),anchors:W.anchor.rows.length,cap:!!W.capDoc,about:W.about,brand:[W.brand.c1,W.brand.c2],lot:D.F.lot.v,st:R.st.value,lt:R.lt.value,page:minus(reportHTML())})})()"""
bad = []


def ok(name, good, got=""):
    print(f"{'OK ' if good else 'BAD'} {name}{'' if good else ': ' + str(got)[:600]}", flush=True)
    if not good:
        bad.append(name)


def fingerprint():
    h = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    f = [re.search(p, h, re.S).group(0) for p in (r"\nfunction pageLines\(.*?\n", r"\nasync function readPdf\(.*?\n}\n", r"\nfunction buildRows\(.*?\n}\n")]
    return int(re.search(r"\nconst READER=(\d+);", h).group(1)), hashlib.sha256("".join(f).encode()).hexdigest()[:16]


def differs(a, b):
    return {k: [str(a[k])[:120], str(b[k])[:120]] for k in a if a[k] != b[k]}


class Page:
    def __init__(self, browser, url, pdfs, script=None):
        self.pg, self.pdfs, self.said = browser.new_page(), pdfs, []
        self.pg.on("dialog", lambda d: (self.said.append(d.message), d.accept()))
        self.errs = []
        self.pg.on("pageerror", lambda e: self.errs.append(str(e)))
        if os.environ.get("PDFJS_DIR"):                     # no internet here: PDF.js from the folder, there from the start as on the site
            self.pg.route("**/*pdf.worker*", lambda r: r.fulfill(path=os.path.join(os.environ["PDFJS_DIR"], "pdf.worker.mjs"), content_type="text/javascript"))
            self.pg.add_init_script("window.pdfjsLib={GlobalWorkerOptions:{},getDocument:a=>({promise:import('/pdfjs/pdf.mjs').then(p=>{p.GlobalWorkerOptions.workerSrc='/pdfjs/pdf.worker.mjs';return p.getDocument(a).promise})})}")
        if script:
            self.pg.add_init_script(script)
        self.pg.goto(url)
        self.reader()

    def reader(self):
        self.pg.wait_for_function("!!window.__ev&&!!(window.pdfjsLib&&window.pdfjsLib.getDocument)", timeout=60000)

    def ev(self, s):
        return self.pg.evaluate("s=>window.__ev(s)", s)

    def wait(self, cond=DOC, t=120000):
        self.pg.wait_for_function(cond, timeout=t)
        self.pg.wait_for_timeout(1300)

    def load(self, name):
        self.reader()
        self.ev("SV.done=false")
        self.pg.set_input_files("#file", os.path.join(self.pdfs, name + ".pdf"))
        self.pg.wait_for_function("window.__ev('SV.opening===null&&!!SV.id&&SV.done')", timeout=300000)
        self.wait()

    def again(self):
        self.pg.wait_for_timeout(1300)
        self.pg.reload()
        self.wait()

    def state(self):
        return json.loads(self.ev(STATE))

    def text(self, q):
        return self.pg.inner_text(q).replace("\n", " ")

    def tab(self, name):
        self.ev(f"openTab('{name}')")
        self.pg.wait_for_timeout(300)

    def keys(self, store):
        return self.pg.evaluate(f"(async()=>window.__ev('svKeys(\"{store}\")'))()")


def typed(p):
    """A refresh gives back everything that was typed, clicked or uploaded, and the report is the same to the letter."""
    pg = p.pg
    p.tab("pulse")
    pg.fill('[data-pu="unl"]', "700")
    p.tab("score")
    pg.fill('[data-view="thesis"]', "Good order book, but the price is <b>full</b>.")
    p.tab("risks")
    pg.locator("[data-star]").nth(2).click()
    p.tab("workbench")
    pg.fill('[data-y="2"][data-k="cash"]', "55.5")
    p.tab("overview")
    pg.fill('[data-fact="band"]', "500 to 520")
    p.tab("comp")
    pg.fill('[data-pc="0"][data-k="pe"]', "33.3")
    pg.fill("#fpQ", "TCS")
    pg.click("#fpAdd")
    pg.wait_for_function("window.__ev('W.results.some(r=>r.sym===\"TCS\")')", timeout=30000)
    p.ev("W.capDoc=JSON.parse(JSON.stringify(D.cap));W.capDoc.file='own chapter.pdf';applyCap();W.anchor={rows:[{name:'SBI Mutual Fund',amt:'40',cat:'mf'},{name:'HDFC Mutual Fund',amt:'30',cat:'mf'}],file:'my list.csv'};renderAll()")
    a = p.state()
    t = time.time()
    p.again()
    b = p.state()
    ok(f"a refresh brings everything back ({time.time() - t:.0f} s)", a == b, differs(a, b))
    ok("on the tab that was open", pg.get_attribute('.tabs button[data-tab="comp"]', "aria-selected") == "true")
    ok("what was typed is there", b["pulse"]["unl"] == "700" and b["years"][2]["cash"] == "55.5" and b["offer"]["price"] == 520 and b["peers"][0]["pe"] == "33.3" and b["anchors"] == 2 and b["cap"] and len(b["stars"]) == 1, b["pulse"])
    n = p.text("#svNote")
    ok("and the page says what came back", all(x in n for x in ("unlisted price", "your own words", "issue details", "figures you changed", "your peer table", "the anchor book", "capital structure file")), n)
    # the typed price of a peer stays, a price from the exchanges does not
    p.ev("W.results[0].price='1';W.results[0].priceSrc='NSE bhavcopy';applyResults(true)")
    p.again()
    ok("prices of the peers are today's again", p.state()["res"] == b["res"], p.state()["res"])
    pg.click('[data-act="svFresh"]')
    p.wait()
    c = p.state()
    ok("start fresh removes all of it", c["pulse"]["unl"] is None and not c["view"]["thesis"] and c["offer"]["price"] == 422 and c["anchors"] == 0 and not c["cap"] and not c["stars"] and "TCS" not in str(c["res"]), c["pulse"])


def shelf(p, first):
    """Several reports, one list."""
    pg = p.pg
    p.tab("score")
    pg.fill('[data-view="thesis"]', "Typed in the last second.")
    pg.reload()
    p.wait()
    ok("words typed just before a refresh are not lost", p.ev("W.view.thesis") == "Typed in the last second.", p.ev("W.view.thesis"))
    ok("and are in the database again", pg.evaluate("localStorage.getItem('ipoview.last')") is None and "last second" in pg.evaluate("(async()=>(await window.__ev(\"svGet('reports',SV.id)\")).w)()"))
    p.ev("W.view.thesis='';renderAll()")
    p.tab("pulse")
    pg.fill('[data-pu="unl"]', "650")
    pg.wait_for_timeout(1300)
    p.load("supreet")
    ok("a second company starts clean", p.ev("W.company") == "Supreet Chemicals Limited" and p.ev("W.pulse.unl") is None)
    ok("both are on the list", pg.locator('[data-act="svOpen"]').count() == 2, p.text("#svBox"))
    pg.locator('[data-act="svOpen"]', has_text="Lalbaba").click()
    pg.wait_for_function("window.__ev('W.company===\"Lalbaba Engineering Limited\"')", timeout=60000)
    p.wait()
    ok("the first opens with what was typed", p.ev("W.pulse.unl") == "650")
    ok("its colours are remembered, so the PDF stays out of memory until a page is opened", p.ev("!!W.brand.src&&!D.pdf"), p.ev("JSON.stringify([W.brand.src,!!D.pdf])"))
    p.ev("openPage(63)")
    pg.wait_for_function("document.querySelector('#vBody canvas')", timeout=60000)
    ok("a page opens as printed", True)
    p.ev("closeViewer()")
    p.load("lalbaba")
    ok("the same file uploaded again brings it back too", p.ev("W.pulse.unl") == "650" and pg.locator('[data-act="svOpen"]').count() == 2)
    p.ev("SV.note='';W.pulse.unl='';svSoon()")
    p.again()
    c = p.state()
    ok("with nothing typed it is the first report again", c["page"] == first["page"], differs(first, c))


def version(p):
    """A report saved by an older version: today's reading replaces the old one, typed entries stay."""
    pg = p.pg
    p.ev("W.pulse.unl='500';W.pulse.unlAt='2026-01-02';W.years[0].cash=99;svSoon()")
    pg.wait_for_timeout(1300)
    good = p.state()
    pg.evaluate(r"""(async()=>{const e=s=>window.__ev(s);const r=await e('svGet("reports",SV.id)');const f=s=>{const w=JSON.parse(s);w.years[2].rev=1;delete w.years[2].nciB;w.offer.shares=7;w.about="old words";w.kpis=[];w.peers=[{name:"Old Peer",pe:1}];return JSON.stringify(w)};
      r.base=f(r.base);r.w=f(r.w);r.build="2020-01-01.1";r.at="2026-01-02T10:00:00.000Z";window.__id=r.id;e('SV.id=null');window.__r=r;await e('svPut("reports",window.__r)');sessionStorage.setItem("ipoview.open",r.id)})()""")
    pg.reload()
    p.wait()
    now = p.state()
    ok("an old report is read with today's version", now["years"] == good["years"] and now["offer"] == good["offer"] and now["about"] == good["about"] and now["peers"] == good["peers"], differs(good, now))
    ok("and warns about an old unlisted price", "is from 2 Jan 2026" in p.text("#svNote"), p.text("#svNote"))
    # the AI's answers travel with the report, so opening it again costs nothing
    p.ev("aiMem().a['x~y']=['1'];aiMem().no['q']=1;aiSave();svSoon()")
    pg.wait_for_timeout(1300)
    pg.evaluate("localStorage.removeItem('ipoview.aicheck')")
    p.again()
    ok("what the AI read is kept with it", p.ev("JSON.stringify([aiMem().a['x~y'],aiMem().no.q])") == '[["1"],1]')
    good_w = pg.evaluate("(async()=>(await window.__ev(\"svGet('reports',SV.id)\")).w)()")
    p.ev("goNew('2099-01-01.1')")
    pg.wait_for_timeout(800)
    p.wait()
    ok("after an update the report opens again by itself", "v=2099" in pg.url and p.ev("W.pulse.unl") == "500")
    # entries that can't be read are left alone, not written over
    p.ev("SV.hold=true;svGet('reports',SV.id).then(r=>{window.__w=r.w;r.w='{broken';r.at=SV.seen;return svPut('reports',r)})")
    pg.wait_for_timeout(400)
    pg.reload()
    pg.wait_for_function("window.__ev&&window.__ev('!!D&&SV.done')", timeout=60000)
    p.tab("pulse")
    pg.fill('[data-pu="unl"]', "1")
    pg.wait_for_timeout(1600)
    left = pg.evaluate("(async()=>(await window.__ev(\"svGet('reports',SV.id)\")).w)()")
    ok("entries that can't be read are kept as they were", left == "{broken" and "couldn’t be put back" in p.text("#svNote") and "Not saved" in p.text("#svState"), [left[:40], p.text("#svNote"), p.text("#svState")])
    pg.evaluate("w=>window.__w=w", json.dumps({**json.loads(good_w), "pulse": {**json.loads(good_w)["pulse"], "unl": "500"}}))
    p.ev("svGet('reports',SV.id).then(r=>{r.w=window.__w;return svPut('reports',r)})")
    pg.wait_for_timeout(400)
    pg.reload()
    p.reader()
    pg.locator('[data-act="svOpen"]', has_text="Lalbaba").click()
    p.wait()
    ok("readable again, they come back", p.ev("W.pulse.unl") == "500")
    p.ev("SV.id&&svPut('text',{id:SV.id,reader:1,z:0,b:new ArrayBuffer(3)})")
    pg.wait_for_timeout(500)
    pg.reload()
    pg.wait_for_function("/couldn’t be opened/.test(document.getElementById('readText').textContent)", timeout=30000)
    pg.reload()
    p.reader()
    pg.wait_for_timeout(1500)
    ok("a report that can't be opened is tried once", p.ev("!D&&!SV.opening"))
    p.load("lalbaba")
    ok("and uploading the file repairs it", p.ev("W.pulse.unl") == "500")


def second_reader(p):
    """The AI check of a saved report is not paid for twice, and an anchor letter from NSE's page stays when NSE has taken its copy down."""
    pg, asked = p.pg, []

    def answer(route):
        head = {"access-control-allow-origin": "*", "access-control-allow-headers": "*"}
        if route.request.method != "POST":
            return route.fulfill(status=204, headers=head)
        b = json.loads(route.request.post_data)
        asked.append(b.get("mode"))
        n = len(b.get("pages", []))
        return route.fulfill(status=200, headers=head, content_type="application/json", body=json.dumps({"a": ["H: March 31, 2026\n1: 5" if b["mode"] != "words" else "OK"] * n, "left": 8000}))
    pg.route("**/check", answer)
    p.ev("aiPut('a-word');W.anchor={rows:[{name:'SBI Mutual Fund',amt:'40',cat:'mf'},{name:'HDFC Mutual Fund',amt:'30',cat:'mf'}],file:'letter (NSE).pdf',src:'nse'};renderAll();aiRun()")
    pg.wait_for_function("window.__ev('!AIS.run&&!!AIS.words')", timeout=60000)
    pg.wait_for_timeout(1500)
    n = len(asked)
    p.ev("SV.hold=true;(async()=>{const r=await svGet('reports',SV.id);r.build='2020-01-01.1';await svPut('reports',r)})()")
    p.again()
    pg.wait_for_timeout(2500)
    ok("the AI check isn't paid for twice", n > 2 and asked.count("words") == 1 and len(asked) == n and p.ev("!!AIS.words&&!AIS.run"), [n, asked])
    ok("the anchor letter stays", p.ev("W.anchor.rows.length") == 2 and p.ev("W.anchor.src") == "nse")
    # the same report in a second tab: what is newer is never overwritten by what is older
    p.ev("window.__r=null;svGet('reports',SV.id).then(r=>{r.at='2099-01-01T00:00:00.000Z';return svPut('reports',r)})")
    pg.wait_for_timeout(400)
    p.ev("W.pulse.unl='1';svSoon()")
    pg.wait_for_timeout(1500)
    ok("a report changed in another tab is not overwritten", "changed in another tab" in p.text("#svState"), p.text("#svState"))
    p.ev("svGet('reports',SV.id).then(r=>{r.at=SV.seen;return svPut('reports',r)})")
    pg.wait_for_timeout(400)
    p.ev("aiPut('');W.anchor={rows:[],file:''};W.pulse.unl='500';renderAll()")
    pg.wait_for_timeout(1500)
    ok("and saving goes on afterwards", "✓ Saved" in p.text("#svState"), p.text("#svState"))
    pg.unroute("**/check")


def record(p, tmp):
    """The scores: noted before the listing, never after it, and set against the exchanges' figures."""
    pg = p.pg
    p.ev("scSet([])")
    p.ev("svNow()")
    pg.wait_for_timeout(300)
    ok("a listed company's score is not noted", p.ev("JSON.stringify(scGet())") == "[]", p.ev("JSON.stringify(scGet())"))
    p.load("supreet")
    # as it stood before its listing: Supreet's own listing is taken out of the files
    p.ev("(()=>{const k=Object.keys(IPOS.by).find(s=>sameName(IPOS.by[s].name,W.company));if(k){IPOS.rows=IPOS.rows.filter(r=>r.sym!==k);delete IPOS.by[k]}const q=Object.keys(SITE.prices.prices).find(s=>sameName(SITE.prices.prices[s].n||'',W.company));if(q)delete SITE.prices.prices[q];LNC=null;renderAll()})()")
    p.ev("svNow()")
    pg.wait_for_timeout(300)
    n = json.loads(p.ev("JSON.stringify(scGet())"))
    s = p.state()
    ok("a score made before the listing is noted with its day and price", len(n) == 1 and n[0]["h"][-1]["st"] == s["st"] and n[0]["h"][-1]["lt"] == s["lt"] and n[0]["h"][-1]["p"] == 142, n)
    # listed now: the last score from before the first trading day counts, later ones never do
    p.ev("""(()=>{const o={sym:"SUPREETX",name:W.company,board:"Main",listed:"2026-05-05",issue:142,open:170.4,close:156.2,adj:1};IPOS.rows.unshift(o);IPOS.by.SUPREETX=o;SITE.prices.prices.SUPREETX={c:127.8,n:W.company};LNC=null;
      scSet([{co:W.company,isin:null,h:[{d:"2026-05-01",st:4,lt:4,p:142},{d:"2026-05-04",st:7.7,lt:6.1,p:142},{d:"2026-05-05",st:9.9,lt:9.9,p:142},{d:"2026-06-05",st:1,lt:1,p:142}]},{co:"Some Company Scored Only After It Listed",isin:null,h:[{d:"2026-06-01",st:9,lt:9,p:10}]}]);
      const q={sym:"LATEX",name:"Some Company Scored Only After It Listed",board:"SME",listed:"2026-05-05",issue:10,open:12,close:12,adj:1};IPOS.rows.unshift(q);IPOS.by.LATEX=q})()""")
    r = json.loads(p.ev("JSON.stringify(scRows().map(z=>[z.r.co,z.e.st,z.e.lt,+z.open.toFixed(3),+z.close.toFixed(3),+z.now.toFixed(3)]))"))
    ok("hindsight never counts", r == [["Supreet Chemicals Limited", 7.7, 6.1, 0.2, 0.1, -0.1]], r)
    p.ev("svNow()")
    pg.wait_for_timeout(300)
    ok("nothing is noted once it trades", len(json.loads(p.ev("JSON.stringify(scGet()[0].h)"))) == 4)
    p.tab("track")
    pg.wait_for_timeout(900)
    t = p.text("#tab-track")
    ok("one listing is too few to judge", "Too early to judge: 1 of the IPOs you scored has listed" in t and "+20%" in t and "−10%" in t, t[:300])
    p.ev("""(()=>{const L=[];for(let i=0;i<24;i++){const hi=i%2,o={sym:"T"+i,name:"Test Company Number "+i,isin:"INE000T010"+String(i).padStart(2,"0"),board:"Main",listed:"2026-01-1"+(i%10),issue:100,open:100,close:hi?120+i:95,adj:1,last:hi?150:80};IPOS.rows.push(o);IPOS.by[o.sym]=o;L.push({co:o.name,isin:o.isin,h:[{d:"2026-01-05",st:hi?8:4,lt:hi?8:4,p:100}]})}scSet(L);renderTracker()})()""")
    t = p.text("#tab-track")
    ok("a clear pattern is said", "From 24 IPOs: those scored 6.5 or more closed the first day at +32% (the typical one), the others −5%. The score has pointed the right way so far." in t, t[:400])
    p.ev("scSet(scGet().map(r=>({...r,h:r.h.map(h=>({...h,st:12-h.st,lt:12-h.lt}))})));renderTracker()")
    ok("a wrong one too", "pointed the wrong way so far: don’t lean on it" in p.text("#tab-track"), p.text("#tab-track")[:400])


def backup(p, browser, url, pdfs, tmp):
    pg = p.pg
    p.ev("W.lt={amt:'512345',fall:'40'};W.view.thesis='My words.';localStorage.setItem('ipoview.aipass','secret-word');watchSet([{name:'Watched Company Limited',dates:[],tests:[]}]);renderAll()")
    pg.wait_for_timeout(1300)
    a = p.state()
    with pg.expect_download() as d:
        pg.locator('[data-act="svBackup"]').click()
    f = os.path.join(tmp, "backup.json")
    d.value.save_as(f)
    raw = open(f, encoding="utf-8").read()
    j = json.loads(raw)
    ok(f"backup file ({len(raw) / 1e6:.0f} MB for {len(j['reports'])} reports)", re.fullmatch(r"IPOView backup \d{4}-\d\d-\d\d\.json", d.value.suggested_filename) and len(j["reports"]) == 2 and all(r["text"] for r in j["reports"]), d.value.suggested_filename)
    ok("no passcode and no private amounts in it", "secret-word" not in raw and "512345" not in raw)
    evil = json.loads(raw)
    q = Page(browser, url, pdfs)
    q.pg.wait_for_timeout(600)
    q.pg.set_input_files("#svFile", f)
    q.pg.wait_for_function("/restored/.test((document.getElementById('svMsg')||{}).textContent)", timeout=60000)
    ok("restored in another browser", "2 reports restored" in q.text("#svMsg") and len(q.keys("text")) == 2, q.text("#svMsg"))
    q.pg.locator('[data-act="svOpen"]', has_text=a["co"]).click()
    q.wait()
    # the first page's IPO list was changed by the test above, so the words and entries are compared, not the listing
    b = q.state()
    ok("with the entries in it", b["view"] == a["view"] and b["years"] == a["years"] and b["about"] == a["about"], differs(a, b))
    q.ev("openPage(63)")
    q.pg.wait_for_function("document.querySelector('#vBody pre')", timeout=30000)
    ok("without the PDF a page shows its text and says why", "itself isn’t in this browser" in q.text("#vBody"), q.text("#vBody")[:200])
    q.ev("closeViewer()")
    ok("scores and watchlist too", len(json.loads(q.ev("JSON.stringify(scGet())"))) >= 24 and q.ev("watchGet()[0].name") == "Watched Company Limited")
    q.pg.set_input_files("#svFile", f)
    q.pg.wait_for_function("/0 reports restored; 2 were already here/.test((document.getElementById('svMsg')||{}).textContent)", timeout=60000)
    ok("a second restore changes nothing", True)
    x = '<img src=x onerror="window.__x=1">'
    r = evil["reports"][0]
    w = json.loads(r["w"])
    w.update(company=x + "Foreign", brand={"c1": "red;}</style>" + x, "c2": "#E0A030", "logo": "javascript:1"}, peers=[{"name": x + "P", "pe": '1">' + x}], pt=1, about=x)
    w["years"][0]["label"] = x + "FY24"
    r.update(id="foreign-1", co=x + "Foreign", at="2099-01-01T00:00:00Z", w=json.dumps(w))
    json.dump(evil, open(os.path.join(tmp, "foreign.json"), "w", encoding="utf-8"))
    q.pg.set_input_files("#svFile", os.path.join(tmp, "foreign.json"))
    q.pg.wait_for_function("/1 report restored/.test((document.getElementById('svMsg')||{}).textContent)", timeout=60000)
    q.pg.locator('[data-act="svOpen"]', has_text="Foreign").click()
    q.pg.wait_for_function("window.__ev('W.company===\"Foreign\"&&SV.done')", timeout=60000)
    for t in ("report", "comp", "workbench", "score", "track", "studio", "lt", "overview"):
        q.tab(t)
    ok("nothing in a foreign file runs", q.pg.evaluate("window.__x") is None and q.ev("W.brand.c1") == "#0E5A5F" and q.ev("W.brand.logo") is None)
    open(os.path.join(tmp, "other.json"), "w").write('{"a":1}')
    q.pg.set_input_files("#svFile", os.path.join(tmp, "other.json"))
    q.pg.wait_for_timeout(500)
    ok("another file is refused", "isn’t an IPOView backup" in q.text("#svMsg"), q.text("#svMsg"))
    q.pg.locator('[data-act="svDel"]').first.click()
    q.pg.wait_for_timeout(700)
    q.tab("pulse")
    q.pg.fill('[data-pu="unl"]', "60")
    q.pg.wait_for_timeout(1400)
    ok("a deleted report is not written again", len(q.keys("reports")) == 2 and len(q.keys("text")) == 2 and "you deleted this report" in q.text("#svState"), q.keys("reports"))
    q.pg.reload()
    q.reader()
    q.pg.wait_for_timeout(1500)
    ok("and does not open again", q.ev("!D"))
    ok("no errors on the page", not p.errs and not q.errs, p.errs + q.errs)
    q.pg.close()


def trouble(browser, url, pdfs):
    """A browser that keeps nothing, and one that is full: the report still opens, and the page says it isn't saved."""
    for name, s in {"refuses storage": "Object.defineProperty(window,'indexedDB',{get(){throw new DOMException('denied','SecurityError')}})", "never answers": "IDBFactory.prototype.open=function(){return {}}"}.items():
        p = Page(browser, url, pdfs, s)
        p.pg.set_input_files("#file", os.path.join(pdfs, "supreet.pdf"))
        p.pg.wait_for_function("window.__ev('!!D&&SV.done')", timeout=300000)
        p.pg.wait_for_timeout(1500)
        ok(f"a browser that {name} still opens a report", p.ev("W.company") == "Supreet Chemicals Limited" and "Saved in" not in p.text("#svState") and (name != "refuses storage" or "Not saved" in p.text("#svState") and "doesn’t let IPOView save" in p.text("#svBox")), p.text("#svState"))
        p.pg.close()
    p = Page(browser, url, pdfs, "const o=IDBObjectStore.prototype.put;IDBObjectStore.prototype.put=function(x){if(this.name==='text'&&window.__full)throw new DOMException('The quota has been exceeded.','QuotaExceededError');return o.call(this,x)}")
    p.load("supreet")
    ok("its PDF is kept", len(p.keys("pdf")) == 1)
    p.pg.evaluate("window.__full=1")
    p.pg.set_input_files("#file", os.path.join(pdfs, "lalbaba.pdf"))
    p.pg.wait_for_function("window.__ev('W.company===\"Lalbaba Engineering Limited\"&&SV.done')", timeout=300000)
    p.pg.wait_for_timeout(1500)
    ok("a full browser gives up old PDFs first, then says so", len(p.keys("pdf")) == 0 and len(p.keys("reports")) == 1 and "no space left" in p.text("#svState"), [p.keys("pdf"), p.text("#svState")])
    p.pg.close()


def main():
    from playwright.sync_api import sync_playwright
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    n, f = fingerprint()
    ok("the reader and its number belong together", READER.get(n) == f, f"READER is {n}, fingerprint {f}: raise READER in index.html and note both in tests/check_saved.py")
    with served(sys.argv[1]) as url, sync_playwright() as pw, tempfile.TemporaryDirectory() as tmp:
        b = pw.chromium.launch()
        p = Page(b, url, sys.argv[1])
        p.pg.wait_for_timeout(500)
        ok("an empty start page offers a restore only", "Restore a backup" in p.text("#svBox") and "Download" not in p.text("#svBox"), p.text("#svBox"))
        p.load("lalbaba")
        first = p.state()
        ok("saved by itself", "✓ Saved in this browser" in p.text("#svState") and [len(p.keys(s)) for s in ("reports", "text", "pdf")] == [1, 1, 1], p.text("#svState"))
        typed(p)
        shelf(p, first)
        version(p)
        second_reader(p)
        record(p, tmp)
        backup(p, b, url, sys.argv[1], tmp)
        trouble(b, url, sys.argv[1])
        b.close()
    print("saved reports work" if not bad else f"{len(bad)} not as they should be")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
