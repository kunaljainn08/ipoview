#!/usr/bin/env python3
"""
Reads every RHP named in tests/facts.json with the page itself and compares what it finds with the facts checked by hand.

    python3 tests/check_facts.py FOLDER_WITH_RHP_PDFS [name name …]

Needs Playwright (pip install playwright; playwright install chromium). The RHPs are large and are not stored here: they are on
SEBI's website, and facts.json gives the file name each one is expected under. PDFJS_DIR points at a folder with pdf.mjs and
pdf.worker.mjs when the machine has no internet access; otherwise the page loads PDF.js from its usual address.
Run it before publishing any change to index.html: every line must say OK.
It then reads the whole PDF note of each document the way a reader would, and names anything that should never be printed: an empty
value, a word split by a printed line, the same sentence twice, or, once the share trades, words meant for people who still apply.
"""
import contextlib, functools, http.server, json, os, re, socketserver, sys, tempfile, threading

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)

# what the page knows about a document, in the shape of facts.json
READ = r"""(()=>{const F=D.F,I=x=>{const d=parseDate(x);return d?[d.getFullYear(),String(d.getMonth()+1).padStart(2,"0"),String(d.getDate()).padStart(2,"0")].join("-"):null};
const w=D.when||{},h=holding(),P=D.part,U=D.per&&D.per.util;const cols=k=>D.per&&D.per[k]?D.per[k].order.map(l=>D.per[k].vals[l]):null;
const S=F.split||{};return JSON.stringify({company:W.company,dates:[I(F.open.v),I(F.close.v),I(w.allot),I(w.list)],fv:F.fv.v,listing:String(F.listing.v||"").replace(/ \(.*/,""),
years:Object.fromEntries(["rev","fin","dep","pat","cfo","cfi","cff","nw","debt","capex"].map(k=>[k,(D.fin&&D.fin.rows||[]).map(r=>r[k])])),
part:P?{lab:P.lab,...P.cur}:null,prev:P&&P.prev?{lab:P.plab,...P.prev}:null,one:Object.fromEntries((D.one&&D.one.rows||[]).map(o=>[o.lab,o.e])),
fresh:num(W.offer.fresh),ofs:num(W.offer.ofs),ofsOnly:!!F.ofsOnly,ofsShares:F.ofsShares.v,freshShares:F.freshShares.v,shares:num(W.offer.shares),
promoters:h?[h.own?h.own[0]:h.pre,h.pre]:null,per:Object.fromEntries(["cust10","cust5","supp10","exp","util"].map(k=>[k,cols(k)])),
utilYearly:U&&U.scale?(Object.values(U.scale)[0]||{}).yr:null,contingent:D.cont?D.cont.amt:null,cases:(D.cases||[]).map(c=>[c.sev,c.label]),
who:F.promoters.v||"",managers:F.brlms.v,uses:(D.uses&&D.uses.objects||[]).map(o=>o.label).join(" | "),lender:isLender(),
reserved:{emp:S.emp?S.emp.cr:null,par:S.par?S.par.cr:null}})})()"""
AFTER = r"""(()=>{const h=holding(),N=nwAfter(),y=W.years[W.years.length-1];return JSON.stringify({promoters:h?[h.own?h.own[1]:h.post,h.post]:null,roe:N?num(y.pat)/N.total*100:null})})()"""


def page_source():
    """index.html with a door into its code, for this test only."""
    h = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    end = "renderAll();\n})();"
    assert h.count(end) == 1, "index.html no longer ends the way this test expects"
    # two functions with one name: the later one silently takes the place of the first
    names = [a or b for a, b in re.findall(r"^(?:async )?function (\w+)|^(?:const|let|var) (\w+)\s*=", h, re.M)]
    twice = sorted({n for n in names if names.count(n) > 1})
    assert not twice, f"declared twice in index.html: {', '.join(twice)}"
    return h.replace(end, "renderAll();\nwindow.__ev=s=>eval(s);\n})();")


@contextlib.contextmanager
def served(pdfs):
    d = tempfile.mkdtemp()
    open(os.path.join(d, "index.html"), "w", encoding="utf-8").write(page_source())
    for n, p in (("data", os.path.join(ROOT, "data")), ("pdfs", os.path.abspath(pdfs)), ("pdfjs", os.environ.get("PDFJS_DIR", ""))):
        if p:
            os.symlink(p, os.path.join(d, n))

    class Quiet(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass
    srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=d))
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{srv.server_address[1]}/"
    finally:
        srv.shutdown()


def near(a, b):
    return a is not None and b is not None and abs(a - b) <= max(0.06, abs(b) * 0.002)


def compare(key, got, after):
    bad = []

    def num(name, a, b):
        if not near(a, b):
            bad.append(f"{name}: read {a}, should be {b}")

    def nums(name, a, b):
        if not a or len(a) != len(b) or not all(near(x, y) for x, y in zip(a, b)):
            bad.append(f"{name}: read {a}, should be {b}")

    for k, v in key.items():
        if k in ("file", "price", "note", "never"):
            continue
        g = got.get(k)
        if k == "dates" and g != v:
            bad.append(f"dates: read {g}, should be {v}")
        elif k in ("company", "listing", "managers", "ofsOnly", "lender") and g != v:
            bad.append(f"{k}: read {g}, should be {v}")
        elif k in ("fv", "fresh", "ofs", "ofsShares", "freshShares", "shares", "contingent", "utilYearly"):
            num(k, g, v)
        elif k in ("years", "per"):
            for q, x in v.items():
                nums(f"{k} {q}", (g or {}).get(q), x)
        elif k in ("part", "prev"):
            if not g or g.get("lab") != v["lab"]:
                bad.append(f"{k}: read {g and g.get('lab')}, should be {v['lab']}")
                continue
            for q, x in v.items():
                if q != "lab":
                    num(f"{v['lab']} {q}", g.get(q), x)
        elif k in ("one", "reserved"):
            for q, x in v.items():
                num(f"{k} {q}", (g or {}).get(q), x)
        elif k == "promoters":
            nums("promoters before the issue", g, v)
        elif k == "after":
            nums("promoters after the issue", (after or {}).get("promoters"), v["promoters"])
            if "roe" in v:
                num("return on equity after the IPO money", (after or {}).get("roe"), v["roe"])
        elif k in ("serious", "lighter"):
            have = [c[1].lower() for c in got["cases"] if c[0] == (3 if k == "serious" else 2)]
            bad += [f"{k} warning not found: {x}" for x in v if not any(x.lower() in h for h in have)]
        elif k == "who":
            if not v and got["who"]:
                bad.append(f"promoters: read {got['who']}, the company has none")
            bad += [f"promoter not named: {x} (read {got['who']})" for x in v if x not in got["who"]]
        elif k == "uses":
            bad += [f"use of money not found: {x}" for x in v if x not in got["uses"]]
    return bad


NEVER = [(r"\bundefined\b|\bNaN\b|\bnull\b|\[object |Infinity", "an empty value is printed"),
         (r"[a-z]- (?!and\b|or\b|to\b)[a-z]", "a word split at the end of a printed line"),
         (r"\ba (?:8\d?(?:\.\d+)?|11|18)%", "“a 18%” instead of “an 18%”"),
         (r"\b0\.0 times\b", "“0.0 times”"), (r"\(\s*\)|,,|;;|\s,\s", "stray punctuation")]
LISTED = [(r"upper band", "still speaks of the upper band"), (r"Minimum application|Allotment Maths|Min\. investment", "still tells how to apply"),
          (r"Institutions are bidding|Heavily oversubscribed|Strong HNI demand", "still argues from the bidding")]


def read_note(pages, listed):
    """What is wrong with the words of the PDF note, page by page."""
    bad, seen = [], {}
    for n, t in enumerate(pages, 1):
        t = re.sub(r"\s+", " ", t)
        for pat, why in NEVER + (LISTED if listed else []):
            for m in list(re.finditer(pat, t, re.I if pat[0] in "uMI" else 0))[:2]:
                bad.append(f"note p. {n}: {why}: …{t[max(0, m.start() - 40):m.end() + 30]}…")
        for x in re.split(r"(?<=[.!?”])\s+(?=[A-Z“•])", t):
            x = x.strip()
            if len(x) < 70 or "educational tool" in x:
                continue
            if x in seen:
                bad.append(f"note p. {n}: the same sentence as on p. {seen[x]}: {x[:90]}…")
            seen[x] = n
    if listed and not any("today’s ₹" in t for t in pages):
        bad.append("note: the share trades, but nothing is measured at today’s price")
    return bad


# a document is tied to its listing by name when it prints no ISIN. Every IPO in data/ipos.json has to find its own share, and, taken
# out of the files as if it had not listed yet, nothing at all: not a company with a similar name, its price or its bids
NAMES = r"""(async()=>{const live=await liveIpo();const D0=D,W0=W.company,B0=IPOS.by,P0=SITE.prices.prices,bad=[];D=null;
for(const o of IPOS.rows){W.company=o.name;IPOS.by=B0;SITE.prices.prices=P0;const t=listedAt();if(!t||t.sym!==o.sym)bad.push(`${o.name}: finds ${t?t.sym:"nothing"}, not ${o.sym}`);
 IPOS.by={...B0};delete IPOS.by[o.sym];SITE.prices.prices={...P0};delete SITE.prices.prices[o.sym];const u=listedAt();if(u)bad.push(`${o.name}: before its listing it is taken for ${u.sym}`);
 const m=liveMatch(live);if(m&&coKey(m.name)!==coKey(o.name))bad.push(`${o.name}: takes the bids of ${m.name}`)}
D=D0;W.company=W0;IPOS.by=B0;SITE.prices.prices=P0;return JSON.stringify([IPOS.rows.length,bad])})()"""


# results after listing are marked on the RHP's own definition of EBITDA: Jio Platforms counts other income in, so its quarter to
# September 2026 (20,901 + 978 on sales of 40,475) passes a test of 51.9% that it would miss without it
MARKS = r"""(()=>{const Q0=QTR;QTR={cols:["end","m","rev","ebitda","pbt","pbe","pat","filed","revP","patP","url","oi"],co:{X:{q:[["2026-09-30",3,40475,20901,11259,11259,8387,"2026-10-30",35000,8000,null,978]]}}};
const f=(oi,n)=>markResult({sym:"X",tests:[{k:"rev",n:15},{k:"ebm",n,oi},{k:"pat",n:15}],fy:null}).ev.map(e=>e.ok);const r=[f(true,51.9),f(false,51.9),f(null,51.9),f(null,50),f(null,55)];QTR=Q0;return JSON.stringify(r)})()"""


def uploads(pg):
    """The made-up files in tests/samples: two results PDFs, one XBRL file and a price file, read the way a visitor uploads them."""
    ev = lambda s: pg.evaluate("s=>window.__ev(s)", s)  # noqa: E731
    here = os.path.join(HERE, "samples")
    ev('openTab("comp")')
    pg.wait_for_timeout(2500)
    ev("W.results=[];renderComp()")
    for i, f in enumerate(("results-a.pdf", "results-b.pdf", "results-c.xml")):
        pg.locator("#rsFile").set_input_files(os.path.join(here, f))
        try:
            pg.wait_for_function(f"window.__ev('W.results.length>{i}')", timeout=30000)
        except Exception:  # noqa: BLE001
            return [f"{f} was not read: {ev('$(`rsStatus`).textContent')}"]
        pg.wait_for_timeout(300)
    pg.locator("#bhFile").set_input_files(os.path.join(here, "bhavcopy.csv"))
    pg.wait_for_timeout(1200)
    got = json.loads(ev("JSON.stringify(W.results.map(r=>[r.name,r.fy,r.x.rev,r.x.pat,r.x.te,r.price]))"))
    want = [["Sample Appliances Limited", "FY26", 4820.6, 223.4, 1873.45, "612.4"], ["Demo Fans Limited", "FY26", 2001.3, 101.5, 665.7, "305.1"],
            ["Example Home Products Limited", "FY26", 3125, 223, 1542.5, ""]]
    return [] if [x[:5] + [x[5] or ""] for x in got] == want else [f"read {got}, should be {want}"]


def main():
    from playwright.sync_api import sync_playwright
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    pdfs, only = sys.argv[1], sys.argv[2:]
    facts = {k: v for k, v in json.load(open(os.path.join(HERE, "facts.json"), encoding="utf-8")).items() if not k.startswith("_")}
    failed = missing = 0
    names = None
    with served(pdfs) as url, sync_playwright() as p:
        b = p.chromium.launch()
        for name, key in facts.items():
            if only and name not in only:
                continue
            f = os.path.join(pdfs, key["file"])
            if not os.path.exists(f):
                print(f"{name:10} no file {key['file']}")
                missing += 1
                continue
            pg = b.new_page()
            pg.goto(url)
            if os.environ.get("PDFJS_DIR"):
                pg.add_script_tag(type="module", content="import * as p from '/pdfjs/pdf.mjs'; p.GlobalWorkerOptions.workerSrc='/pdfjs/pdf.worker.mjs'; window.pdfjsLib=p;")
                pg.route("**/*pdf.worker*", lambda r: r.fulfill(path=os.path.join(os.environ["PDFJS_DIR"], "pdf.worker.mjs"), content_type="text/javascript"))
            pg.wait_for_function("!!(window.pdfjsLib&&window.pdfjsLib.getDocument)", timeout=60000)
            pg.set_input_files("#file", f)
            pg.wait_for_function("/^Done|could|Couldn|scan/.test(document.getElementById('readText').textContent)", timeout=900000)
            got = json.loads(pg.evaluate("s=>window.__ev(s)", READ))
            after = None
            if "after" in key:
                if "price" in key:
                    pg.evaluate("s=>window.__ev(s)", f'W.offer.price="{key["price"]}";deriveOffer()')
                after = json.loads(pg.evaluate("s=>window.__ev(s)", AFTER))
            bad = compare(key, got, after)
            pg.wait_for_timeout(1500)                       # peers, prices and benchmarks arrive after the document
            pg.evaluate("s=>window.__ev(s)", 'openTab("report")')
            pg.wait_for_timeout(1500)
            listed = pg.evaluate("s=>window.__ev(s)", "(T=>!!(T&&T.list&&T.px))(listedNow())")
            pages = [pg.locator("#rptPrev .rp").nth(i).inner_text() for i in range(pg.locator("#rptPrev .rp").count())] or ["undefined"]
            bad += read_note(pages, listed)
            words = re.sub(r"\s+", " ", " ".join(pages)).lower()
            bad += [f"note: missing “{x}”" for x in key.get("note", []) if x.lower() not in words]
            bad += [f"note: still says “{x}”" for x in key.get("never", []) if x.lower() in words]
            if names is None:
                names, wrong = json.loads(pg.evaluate("s=>window.__ev(s)", NAMES))
                print(f"names      {'OK, ' + str(names) + ' listings' if not wrong else str(len(wrong)) + ' wrong: ' + '; '.join(wrong[:12])}", flush=True)
                failed += bool(wrong)
                marks = json.loads(pg.evaluate("s=>window.__ev(s)", MARKS))
                want = [[True, m, False] for m in (True, False, None, True, False)]
                print(f"marks      {'OK' if marks == want else f'{marks}, should be {want}'}", flush=True)
                failed += marks != want
                pg2 = b.new_page()
                pg2.goto(url)
                if os.environ.get("PDFJS_DIR"):
                    pg2.add_script_tag(type="module", content="import * as p from '/pdfjs/pdf.mjs'; p.GlobalWorkerOptions.workerSrc='/pdfjs/pdf.worker.mjs'; window.pdfjsLib=p;")
                    pg2.route("**/*pdf.worker*", lambda r: r.fulfill(path=os.path.join(os.environ["PDFJS_DIR"], "pdf.worker.mjs"), content_type="text/javascript"))
                pg2.wait_for_function("!!(window.pdfjsLib&&window.pdfjsLib.getDocument)", timeout=60000)
                wrong = uploads(pg2)
                pg2.close()
                print(f"uploads    {'OK' if not wrong else wrong[0]}", flush=True)
                failed += bool(wrong)
            print(f"{name:10} {'OK' if not bad else str(len(bad)) + ' differ'}", flush=True)
            for x in bad:
                print("     ", x, flush=True)
            failed += bool(bad)
            pg.close()
        b.close()
    print("all facts match" if not failed and not missing else f"{failed} documents differ, {missing} missing")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
