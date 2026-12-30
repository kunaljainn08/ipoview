#!/usr/bin/env python3
"""
Reads every RHP named in tests/facts.json with the page itself and compares what it finds with the facts checked by hand.

    python3 tests/check_facts.py FOLDER_WITH_RHP_PDFS [name name …]

Needs Playwright (pip install playwright; playwright install chromium). The RHPs are large and are not stored here: they are on
SEBI's website, and facts.json gives the file name each one is expected under. PDFJS_DIR points at a folder with pdf.mjs and
pdf.worker.mjs when the machine has no internet access; otherwise the page loads PDF.js from its usual address.
A document of which only the text is at hand can stand in the folder as NAME.json ({"pages": […], "grid": […]}, what the page itself reads
from the PDF). Run it before publishing any change to index.html: every line must say OK.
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
own:(()=>{const y=W.years[W.years.length-1]||{},A=analyse(),r=A.rows[A.rows.length-1]||{};return [y.nci??0,r.roe!=null?+(r.roe*100).toFixed(2):null]})(),nciOpen:D.fin&&D.fin.nciOpen||null,stake:W.years.map(y=>y.nciB??0),stakeOpen:D.fin&&D.fin.nciBOpen||null,years:Object.fromEntries(["rev","gp","fin","dep","pat","cfo","cfi","cff","nw","debt","capex","rec","invb","pay","unb","nci","pbt","cx2"].map(k=>[k,(D.fin&&D.fin.rows||[]).map(r=>r[k])])),
part:P?{lab:P.lab,...P.cur}:null,prev:P&&P.prev?{lab:P.plab,...P.prev}:null,one:Object.fromEntries((D.one&&D.one.rows||[]).map(o=>[o.lab,o.e])),
fresh:num(W.offer.fresh),ofs:num(W.offer.ofs),ofsOnly:!!F.ofsOnly,ofsShares:F.ofsShares.v,freshShares:F.freshShares.v,shares:num(W.offer.shares),
promoters:h?[h.own?h.own[0]:h.pre,h.pre]:null,per:Object.fromEntries(["cust10","cust5","supp10","exp","util"].map(k=>[k,cols(k)])),
utilYearly:U&&U.scale?(Object.values(U.scale)[0]||{}).yr:null,contingent:D.cont?D.cont.amt:null,cases:(D.cases||[]).map(c=>[c.sev,c.label]),
who:F.promoters.v||"",managers:F.brlms.v,uses:(D.uses&&D.uses.objects||[]).map(o=>o.label).join(" | "),lender:isLender(),
reserved:{emp:S.emp?S.emp.cr:null,par:S.par?S.par.cr:null},money:(D.uses&&D.uses.objects||[]).map(o=>[o.label,o.amt??null,o.need??null]),repay:num(W.debtRepay),
holders:[...(D.cap&&D.cap.holders||[]),...(D.cap&&D.cap.promoters||[])].map(h=>[h.name,h.shares]),
plans:D.biz.strategies,noAnchor:D.noAnchor||null,peers:W.peers.map(p=>p.name),peerKpis:Object.fromEntries((D.pkpi&&D.pkpi.latest?D.pkpi.latest.rows:[]).map(r=>[r.name,["own",0,1,2,3,4,5,6].map(k=>r.vals[k]??null)])),
waca:(D.cap&&D.cap.waca||[]).map(h=>[h.name,h.shares,h.cost]),oneAll:(D.one&&D.one.rows||[]).filter(o=>Math.abs(o.e)>=0.05).map(o=>o.lab),
kpis:(D.kpi&&D.kpi.rows||[]).filter(r=>!kpiDup(r)).map(r=>[r.name,r.unit||"",Object.keys(r.vals).sort().map(k=>r.vals[k])])})})()"""
# what a report rests on: the figures that must not move when a file is added, and the points the page itself wants settled
FIGS = r"""(()=>{const X=ctx(),Z=deep(X.A,X.S,X.R,X.M,X.CD),b=Z.bands.hi||{},h=holding(),q=x=>x==null||!isFinite(x)?null:+(+x).toFixed(4);
return JSON.stringify({shares:q(num(W.offer.shares)),mcap:q(b.mc),pe:q(b.pe),pre:q(num(W.offer.promPre)),post:q(num(W.offer.promPost)),group:h?[q(h.pre),q(h.post)]:null,fresh:q(num(W.offer.fresh)),repay:q(num(W.debtRepay)),
uses:(D.uses&&D.uses.objects||[]).map(o=>[o.label,o.amt??null]),scores:[q(X.R.st.value),q(X.R.lt.value)]})})()"""
PROOF = r"""(()=>JSON.stringify({ok:!!(D.shares&&D.shares.ok),by:D.shares&&D.shares.by?D.shares.by.length:0,not:D.shares&&D.shares.not||[],costs:(D.fin&&D.fin.costs||[]).length,lines:D.fin&&D.fin.proven||[],
sums:calcCheck().filter(x=>!x.ok).map(x=>`${x.l}: printed ${x.shown}, again ${x.calc}`),
  ai:(()=>{const R=aiRows(),o={n:0,own:0,blind:[]};R.forEach(r=>Object.entries(r.v).forEach(([k,x])=>{if(!x||r.calc.includes(k))return;const u=r.u==="cr"?aiUnits(r):new Set([1]);const f=[...u].find(f=>aiSame(r,x,(x/f).toFixed(4)));if(!f)return;const raw=(x/f).toFixed(4);o.n++;if(!aiSame(r,x,raw))o.own++;[x*1.05,x*2].forEach(y=>{if(aiSame(r,y,raw)&&Math.abs(y-x)>0.02&&r.u!=="cr")o.blind.push(r.l+" "+k)})}));return {n:o.n,own:o.own,blind:o.blind.slice(0,3)}})(),
  lay:[...document.querySelectorAll("#rptPrev .rep2>.rp:not(.p1)")].flatMap((p,i,A)=>{const lim=p.querySelector(":scope>.r-foot").offsetTop-10,K=[...p.children].filter(c=>!c.matches(".r-top,.r-h,.r-foot,.wm,style")),b=Math.max(0,...K.map(c=>c.offsetTop+c.offsetHeight)),o=[];if(b>lim+2)o.push(`page ${i+2} runs into its foot`);if(i<A.length-1&&b<lim*0.6)o.push(`page ${i+2} is ${Math.round(b/lim*100)}% full`);const t=p.querySelector(":scope>table[data-split]");if(t&&t.previousElementSibling&&A[i-1]&&(()=>{const z=[...A[i-1].querySelectorAll(":scope>table")].pop();return z&&z.tBodies[0].rows.length+t.tBodies[0].rows.length<=9})())o.push(`a table of nine rows or fewer is cut between pages ${i+1} and ${i+2}`);return o}),
gp:(D.fin&&D.fin.rows||[]).map(r=>r.gp??null),nd:!!(D.fin&&D.fin.noDirect),must:mustFix().map(m=>m.t),digits:(e=>e?getComputedStyle(e).fontVariantNumeric:"")(document.querySelector("#rptPrev .rep2 td"))}))()"""
# the separate "Capital Structure" file from NSE is a chapter of the RHP. It is put through the page's own upload, first the document's own
# chapter, then a made-up company's, then one with nothing but a lock-in sentence (whose count was once taken for the whole company's)
CHAPTER = r"""(async kind=>{const s=D.sec.capital;const O=["CAPITAL STRUCTURE\nThe share capital of Sample Appliances Limited, as at the date of this Red Herring Prospectus, is set out below:\nA. Authorised share capital\n60,00,000 Equity Shares of face value of \u20b9 10 each   600.00   -\nB. Issued, subscribed and paid-up share capital before the Issue\n45,29,000 Equity Shares of face value of \u20b9 10 each   452.90   -\nC. Present Issue\n20,00,000 Equity Shares of face value of \u20b9 10 each   200.00   [\u25cf]\nD. Issued, subscribed and paid-up share capital after the Issue\n65,29,000 Equity Shares of face value of \u20b9 10 each   652.90   [\u25cf]"],
L=["CAPITAL STRUCTURE\nDetails of Promoters\u2019 contribution locked in for three years\n19,28,320 Equity Shares held by our Promoters, constituting 20.00% of the post-Issue paid-up equity share capital of our Company, before the Issue, shall be locked in for a period of three years."];
const P=kind==="own"?D.pages.slice(s.start-1,s.end):kind==="other"?O:L,keep=[window.pdfjsLib,pageLines];
window.pdfjsLib={GlobalWorkerOptions:{},getDocument:()=>({promise:Promise.resolve({numPages:P.length,getPage:async i=>({getTextContent:async()=>({items:[],t:P[i-1]}),cleanup(){}})})})};pageLines=tc=>tc.t;
try{await loadCap(new File(["%PDF-1.4"],kind+" chapter.pdf",{type:"application/pdf"}))}finally{window.pdfjsLib=keep[0];pageLines=keep[1]}
const N=D.capNote;return JSON.stringify(N?{bad:!!N.bad,same:!!N.same,t:N.t}:null)})"""
# an anchor letter for a made-up company, then the same letter with this company's name on it
LETTER = r"""(async own=>{const co=own?W.company:"Sample Appliances Limited",P=own&&fin(num(W.offer.price))?num(W.offer.price):200,q=qibCr(),n=Math.max(300,Math.floor((q||60)*0.5*1e7/P/3)),f=x=>Math.round(x).toLocaleString("en-IN");
const row=(i,a)=>`${i} ${a} ${f(n)} 33.33% ${P} ${f(n*P)}.00`;const T=["Date: December 9, 2026",co,`Sub: Initial public offering of equity shares of ${co} (the \u201cIssue\u201d)`,`The IPO Committee has finalized allocation of ${f(n*3)} Equity Shares, to Anchor Investors at Anchor Investor Allocation Price of \u20b9 ${P} per Equity Share in the following manner:`,"Sr. No. Name of Anchor Investor No. of Equity Shares Allocated % of Anchor Investor Portion Bid Price Total Amount Allocated",row(1,"HDFC MUTUAL FUND - HDFC FLEXI CAP FUND"),row(2,"SBI LIFE INSURANCE COMPANY LIMITED"),row(3,"GOLDMAN SACHS FUNDS - INDIA EQUITY PORTFOLIO"),`Total ${f(n*3)} 100.00% ${f(n*3*P)}.00`].join("\n");
const keep=[readAnchorFile,anchorAiCheck];readAnchorFile=async()=>({text:T,grid:[],ocr:false});anchorAiCheck=async()=>null;try{await loadAnchor(new File(["x"],own?"own letter.pdf":"other letter.pdf"))}finally{readAnchorFile=keep[0];anchorAiCheck=keep[1]}
const A=anchorStats();return JSON.stringify({rows:W.anchor&&W.anchor.rows?W.anchor.rows.length:0,used:A?A.n:0,said:checklistItems().some(c=>/anchor letter .* left out/.test(c.t)),must:mustFix().map(m=>m.t)})})"""
AFTER = r"""(()=>{const h=holding(),N=nwAfter(),y=W.years[W.years.length-1];return JSON.stringify({promoters:h?[h.own?h.own[1]:h.post,h.post]:null,roe:N?num(y.pat)/N.total*100:null})})()"""


def page_source():
    """index.html with a door into its code, for this test only."""
    h = open(os.path.join(ROOT, "index.html"), encoding="utf-8").read()
    end = "renderAll();\n})();"
    assert h.count(end) == 1, "index.html no longer ends the way this test expects"
    # an open page compares its own build with data/version.json to tell the visitor that the site has been updated
    build = re.search(r'<meta name="ipoview-build" content="([^"]+)">', h).group(1)
    assert json.load(open(os.path.join(ROOT, "data", "version.json")))["build"] == build, "data/version.json and index.html name different builds"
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
        if k in ("file", "price", "note", "never", "typed", "clash"):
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
            if k == "one":
                bad += [f"a one-time item is read for {q}, where there is none" for q in got["oneAll"] if q not in v]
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
        elif k == "money":
            have = got["money"]
            for label, amt, need in v:
                m = next((x for x in have if label.lower() in x[0].lower()), None)
                if not m:
                    bad.append(f"use of money not found: {label}")
                elif any((a is None) != (b is None) or (b is not None and not near(a, b)) for a, b in zip(m[1:], (amt, need))):
                    bad.append(f"use of money “{label}”: read {m[1:]}, should be {[amt, need]}")
            if len(have) != len(v):
                bad.append(f"use of money: {len(have)} objects read, should be {len(v)}")
        elif k == "repay":
            num("debt repaid from the issue", g, v)
        elif k == "holders":
            bad += [f"shareholder not found: {x} (read {[z[0] for z in got['holders']][:8]})" for x in v if x not in got["holders"]]
        elif k == "kpis":
            for x in v:                                     # a name, or [name, values from the oldest year to the newest]
                n, vals = (x, None) if isinstance(x, str) else x
                m = next((q for q in got["kpis"] if n.lower() in q[0].lower()), None)
                if not m:
                    bad.append(f"KPI not found: {n}")
                elif vals and m[2] != vals:
                    bad.append(f"KPI “{n}”: read {m[2]}, should be {vals}")
        elif k == "plans":
            if len(g) != len(v) or any(x.lower() not in y.lower() for x, y in zip(v, g)):
                bad.append(f"what the company plans: read {g}, should be {v}")
        elif k == "noAnchor" and g != v:
            bad.append(f"the page that says there is no anchor portion: read {g}, should be {v}")
        elif k == "peers":
            if len(g) != len(v) or any(x.lower() not in y.lower() for x, y in zip(v, g)):
                bad.append(f"listed peers: read {g}, should be {v}")
        elif k == "peerKpis":                               # the company's own figure, then the peers in their order
            for q, x in v.items():
                if (g.get(q) or [])[:len(x)] != x:
                    bad.append(f"peers' KPI “{q}”: read {(g.get(q) or sorted(g))[:9]}, should be {x}")
        elif k == "waca" and g != v:
            bad.append(f"what holders paid: read {g}, should be {v}")
        elif k == "own":                                    # the part of outside shareholders, and ROE on the owners' profit
            nums("outside shareholders' profit and ROE", got["own"], v)
        elif k == "stake":                                  # what the balance sheet leaves to outside shareholders of subsidiaries
            nums("stake of outside shareholders", got["stake"], v)
        elif k == "evx" and not near(got.get("evx"), v[1]):
            bad.append(f"EV/EBITDA at ₹{v[0]}: {got.get('evx')}, should be {v[1]}")
        elif k == "uses":
            bad += [f"use of money not found: {x}" for x in v if x not in got["uses"]]
    if "stake" not in key and any(got["stake"]):
        bad.append(f"a stake of outside shareholders is read where there is none: {got['stake']}")
    if got.get("stakeOpen"):
        bad.append(f"the stake of outside shareholders on the balance sheet (p. {got['stakeOpen']}) is not confirmed")
    return bad


# EV/EBITDA at a price, as the valuation table prints it
EVX = r"""(p=>{const q=W.offer.price;W.offer.price=p;deriveOffer();const X=ctx(),v=deep(X.A,X.S,X.R,X.M,X.CD).bands.hi.ev;W.offer.price=q;deriveOffer();return v})"""
# the report as it is kept in the browser: with something typed in it, saved and opened again, it is the same report to the letter
AGAIN = r"""(async()=>{const wait=async f=>{for(let i=0;i<400&&!f();i++)await new Promise(k=>setTimeout(k,100));return !!f()},st=()=>SV.done&&SV.ready&&!!SV.at;
if(!await wait(st))return JSON.stringify("it was never saved: "+SV.msg);W.pulse.unl="123";W.view.thesis="Words typed by the reader.";deriveOffer();renderAll();const a=minus(reportHTML());await svNow();await svOpen(SV.id);await wait(st);await new Promise(k=>setTimeout(k,900));
const b=minus(reportHTML());let i=0;while(i<a.length&&a[i]===b[i])i++;return JSON.stringify(a===b?null:`opened again it differs: …${a.slice(Math.max(0,i-50),i+70)}… became …${b.slice(Math.max(0,i-50),i+70)}…`)})()"""


def prove(p, key):
    """What must hold for every document, whatever it is: nothing is printed that the document's own totals don't confirm."""
    bad = []
    if p.get("nciOpen"):
        bad.append(f"the split of profit with outside shareholders (p. {p['nciOpen']}) is not confirmed")
    if not p["ok"] or p["by"] < 2:
        bad.append(f"the share count is confirmed in {p['by']} place(s) only")
    if p["not"]:
        bad.append(f"the share count is contradicted: {p['not']}")
    if not p["costs"]:
        bad.append("no profit and loss statement whose expense lines add up to total expenses")
    if not {"fin", "dep"} & set(p["lines"]):
        bad.append("neither finance costs nor depreciation come from a statement that adds up")
    if not p["nd"] and any(x is None for x in p["gp"]):
        bad.append(f"gross profit is missing for a year: {p['gp']}")
    if p["must"]:
        bad += [f"the page wants this settled: {m}" for m in p["must"]]
    bad += [f"layout: {x}" for x in p.get("lay", [])]
    bad += [f"second sum: {x}" for x in p["sums"]]
    if p["ai"]["n"] < 30 or p["ai"]["own"] or p["ai"]["blind"]:
        bad.append(f"AI check: {p['ai']}")
    if p["digits"] not in ("normal", ""):
        bad.append(f"figures are set with “{p['digits']}”, which leaves gaps in the PDF")
    return bad


NEVER = [(r"(?:Equity|Turnover(?: Ratio)?|Current Ratio|Days|EPS) ₹ cr\b", "a ratio in rupees"), (r"\bUp\s?to\s+Up\s?to\b", "a table heading in a name"), (r"\b(?:from|of|with|and|by|the|which|that)\.\s+p\.\s*\d", "a sentence cut short"),
         (r"\d  +%|₹ +\d+ +\.", "a gap inside a figure"), (r"\d\.\d{1,2}\s*%\s*\((?:1[0-9]{2}|[2-9][0-9]{2})\.\d%\)", "a share above 100%"),
         (r"\bundefined\b|\bNaN\b|\bnull\b|\[object |Infinity", "an empty value is printed"),
         (r"[a-z]- (?!and\b|or\b|to\b)[a-z]", "a word split at the end of a printed line"),
         (r"\ba (?:8\d?(?:\.\d+)?|11|18)%", "“a 18%” instead of “an 18%”"),
         (r"\b0\.0 times\b", "“0.0 times”"), (r"external sector|merchandise exports", "a line about the whole economy, not the trade"), (r"\(\s*\)|,,|;;|\s,\s", "stray punctuation")]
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


# the stake of outside shareholders in the older format of SMEs, which prints no total equity: read when two balance sheets carry the same
# line, asked for when only one does, and never taken from the split of the year's profit
STAKE = r"""(()=>{const row=(t,...v)=>({cells:[{s:t,x0:20,x1:200},...v.map((s,i)=>({s,x0:300+i*80,x1:350+i*80}))]});
const bs=[row("As at March 31,","2026","2025"),row("(a) Share Capital","1,000.00","1,000.00"),row("(b) Reserves and Surplus","4,200.50","2,900.25"),row("(2) Minority Interest","310.40","120.10"),row("(3) Non-current liabilities"),row("(a) Long-term borrowings","900.00","800.00")];
const pl=[row("(b) Reserves and Surplus transferred","4,200.50","2,900.25"),row("Minority interest in profit for the year","55.00","44.00")];
const f=pages=>{const grid=pages,txt=grid.map(g=>g.map(r=>r.cells.map(c=>c.s).join(" ")).join("\\n"));const F={years:[2025,2026],rows:[{ebitda:12},{ebitda:15}],src:{},pick:{nw:{unit:100,vals:{2025:3900.25,2026:5200.5}}}};outsideStake(F,grid,txt);return [F.rows.map(r=>r.nciB??null),F.src.nciB||null,F.nciBOpen||null]};
return JSON.stringify([f([[],bs,pl,bs]),f([bs,pl]),f([pl])])})()"""


# layouts that were once misread, as small made-up tables: columns that show the change between two years, a figure printed on a line of its own,
# numbering with no space after it, "Profit (Before Tax)" in brackets, the share of associates between two profit lines, a percentage of one line
# of business, and an EBITDA that the profit read doesn't come near
TABLES = r"""(()=>{let y=800;const row=(t,...v)=>({y:y-=12,fs:9,cells:[...(t?[{s:t,x0:40,x1:40+t.length*4}]:[]),...v.filter(z=>z).map(([s,x])=>({s,x0:x-s.length*4,x1:x}))]});
const X=[300,380,460,540],R=(t,...v)=>row(t,...v.map((s,i)=>s==null?null:[s,X[i]])),txt=G=>G.map(g=>g.map(r=>r.cells.map(c=>c.s).join("   ")).join("\n"));
const H=()=>[R("(₹ in lakhs)"),R("Particulars","Q1 FY27","Fiscal 2026","Fiscal 2025","Fiscal 2024")],HC=()=>[R("(₹ in lakhs)"),R("Particulars","Fiscal 2026","Fiscal 2025","Change in lakhs","Change in %")];
const rev=()=>R("I. Revenue from operations","500.00","2,000.00","1,500.00","1,000.00"),vals=(F,k)=>(F&&F.cand[k]||[]).map(c=>Object.keys(c.vals).sort().map(z=>c.vals[z]));
const read=(...G)=>extractFinancialsGrid(G,txt(G),{}),same=(a,b)=>JSON.stringify(a)===JSON.stringify(b),bad=[];const is=(n,a,b)=>{if(!same(a,b))bad.push(n+": "+JSON.stringify(a)+", should be "+JSON.stringify(b))};
is("change columns with a heading",vals(read([...H(),rev()],[...HC(),R("Profit before tax","210.00","160.00","50.00","31.25")]),"pbt"),[[160,210]]);
is("change columns with no heading",vals(read([...H(),rev()],[R("(₹ in lakhs)"),R("Particulars","Fiscal 2026","Fiscal 2025"),R("Profit before tax","210.00","160.00","50.00","31.25")]),"pbt"),[[160,210]]);
is("a fall in brackets",vals(read([...H(),rev()],[...HC(),R("Profit before tax","118.00","160.00","(42.00)","(26.25%)")]),"pbt"),[]);
is("three years stay three years",vals(read([...H(),rev(),R("Profit before tax","40.00","210.00","160.00","90.00")]),"pbt"),[[90,160,210]]);
is("a figure on the next line",vals(read([...H(),rev(),R("Profit before tax","40.00","210.00","160.00"),R("",null,null,null,"90.00")]),"pbt"),[[160,210]]);
is("profit before tax and associates",vals(read([...H(),rev(),R("Profit Before Tax & Associates","40.00","211.00","161.00","91.00")]),"pbt"),[]);
const st=(as,ex)=>[...H(),rev(),R("II. Other income","-","-","-","-"),R("III.Total Income","500.00","2,000.00","1,500.00","1,000.00"),R("IV. Expenses"),R("Cost of materials consumed","300.00","1,200.00","900.00","600.00"),R("Employee benefits expense","50.00","200.00","150.00","100.00"),R("Finance costs","10.00","40.00","30.00","20.00"),R("Depreciation and amortisation expense","5.00","20.00","15.00","10.00"),R("Other expenses","65.00","260.00","195.00","130.00"),
 R("V.Total expenses","430.00","1,720.00","1,290.00","860.00"),R("VI. Restated Profit before exceptional items and tax","70.00","280.00","210.00","140.00"),...(as?[R("Share of loss of associates","-","(30.00)","-","-")]:[]),R("VII. Exceptional items",...(ex?["-","(30.00)","-","-"]:["-","-","-","-"])),
 R("VIII.Restated Profit (Before Tax) for the Year","70.00","250.00","210.00","140.00"),R("Current tax","20.00","60.00","50.00","40.00"),R("IX. Restated Profit (after tax) for the year","50.00","190.00","160.00","100.00"),R("Employee count"),R("Restated Statement of Profit and Loss")];
const full=(...G)=>{const P=txt(G),F=extractFinancialsGrid(G,P,{});provenGP(F,G,P);settlePBT(F);return [F,P]};
{const [F,P]=full(st(true,false));is("the statement that adds up",[F.proven.slice().sort(),F.rows.map(r=>r.pbt),F.rows.map(r=>r.gp)],[["dep","fin","pat","pbt"],[1.4,2.1,2.5],[4,6,8]]);is("the share of associates is no one-time item",oneTime(F,null,P),null)}
{const [F,P]=full(st(false,true));is("a one-time charge",(oneTime(F,null,P)||{rows:[]}).rows.map(o=>[o.lab,+o.e.toFixed(2),+o.pbe.toFixed(2)]),[["FY26",-0.3,2.8]])}
{const g=[...H(),rev(),R("Profit before tax","70.00","250.00","210.00","140.00")],h=[...H(),R("Profit before exceptional items and tax","70.00","280.00","210.00","140.00")];const [F,P]=full(g,h);is("two lines of two tables are no one-time item",oneTime(F,null,P),null)}
const eb=(p,proven)=>{const F={years:[2025,2026],proven,checks:{ok:false},src:{pbt:9},rows:[{rev:900,fin:10,dep:20,pbt:p[0]},{rev:1000,fin:12,dep:22,pbt:p[1]}],pick:{pbt:{unit:1,page:9,vals:{2025:p[0],2026:p[1]}},pbe:{unit:1,page:7,vals:{2025:60,2026:70}},ebitda:{unit:1,page:3,vals:{2025:90,2026:104}}}};settlePBT(F);return [F.rows.map(r=>r.pbt??null),!!F.pick.pbe,F.pbtOut?F.pbtOut.page:0,F.ebOdd?F.ebOdd.page:0,F.checks.ok]};
is("a profit far from EBITDA is left out",eb([-5,-40],[]),[[null,null],false,9,0,false]);is("unless the statement proves it",eb([-5,-40],["pbt"]),[[-5,-40],true,0,3,false]);is("a profit that fits stays",eb([60,70],[]),[[60,70],true,0,0,true]);
const seg=["Set out below is the revenue of our trading business","Particulars Fiscal 2026 Fiscal 2025","Exports 900.00 90.00% 700.00 87.50%"].join("\n"),all=["Particulars Fiscal 2026 Fiscal 2025","Export Revenue (in %) 45.00% 46.67%"].join("\n"),PF=x=>{const r=periodFacts(x,{},{years:[2025,2026],rows:[{rev:15},{rev:20}]},null);return r&&r.exp?[r.exp.page,r.exp.vals.FY26,r.exp.vals.FY25]:null};
is("exports as a share of all sales",PF([seg,all]),[2,45,46.67]);is("not of one line of business",PF([seg]),null);
return JSON.stringify(bad)})()"""


# today's price stands rounded in the heading of the valuation table: whatever the price, the page's second sum must not call the figures below it wrong
PRICES = r"""(()=>{const T=listedNow(),k=T&&T.sym&&SITE.prices.prices[T.sym];if(!k)return JSON.stringify(null);const c=k.c,bad=[];
for(const p of [16.44,68.35,99.96,100.5,108.55,143.38,1085.7,2400.45]){k.c=p;LNC=null;const t=listedNow();if(!t||t.px!==p||calcCheck().some(x=>!x.ok))bad.push(p)}k.c=c;LNC=null;return JSON.stringify(bad)})()"""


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
            text = os.path.splitext(f)[0] + ".json"
            if not os.path.exists(f) and not os.path.exists(text):
                print(f"{name:10} no file {key['file']}")
                missing += 1
                continue
            pg = b.new_page()
            pg.goto(url)
            if os.environ.get("PDFJS_DIR"):
                pg.add_script_tag(type="module", content="import * as p from '/pdfjs/pdf.mjs'; p.GlobalWorkerOptions.workerSrc='/pdfjs/pdf.worker.mjs'; window.pdfjsLib=p;")
                pg.route("**/*pdf.worker*", lambda r: r.fulfill(path=os.path.join(os.environ["PDFJS_DIR"], "pdf.worker.mjs"), content_type="text/javascript"))
            pg.wait_for_function("!!(window.pdfjsLib&&window.pdfjsLib.getDocument)", timeout=60000)
            if not os.path.exists(f):
                pg.evaluate("d=>{window.__doc=d}", json.load(open(text, encoding="utf-8")))
                pg.evaluate("s=>window.__ev(s)", "readPdf=async()=>({pdf:null,pages:window.__doc.pages,grid:window.__doc.grid})")
                f = {"name": key["file"], "mimeType": "application/pdf", "buffer": b"%PDF-1.4 the text of " + name.encode()}
            pg.set_input_files("#file", f)
            pg.wait_for_function("/^Done|could|Couldn|scan/.test(document.getElementById('readText').textContent)", timeout=900000)
            got = json.loads(pg.evaluate("s=>window.__ev(s)", READ))
            after = None
            if "after" in key:
                if "price" in key:
                    pg.evaluate("s=>window.__ev(s)", f'W.offer.price="{key["price"]}";deriveOffer()')
                after = json.loads(pg.evaluate("s=>window.__ev(s)", AFTER))
            if "evx" in key:
                got["evx"] = pg.evaluate("s=>window.__ev(s)", EVX + f"({key['evx'][0]})")
            bad = compare(key, got, after)
            for k, v in key.get("typed", {}).items():
                pg.evaluate("s=>window.__ev(s)", f"{k}={json.dumps(str(v))}")
            if "typed" in key:
                pg.evaluate("s=>window.__ev(s)", "deriveOffer();renderAll()")
            pg.wait_for_timeout(1500)                       # peers, prices and benchmarks arrive after the document
            pg.evaluate("s=>window.__ev(s)", 'openTab("report")')
            pg.wait_for_timeout(1500)
            listed = pg.evaluate("s=>window.__ev(s)", "(T=>!!(T&&T.list&&T.px))(listedNow())")
            pages = [pg.locator("#rptPrev .rp").nth(i).inner_text() for i in range(pg.locator("#rptPrev .rp").count())] or ["undefined"]
            bad += read_note(pages, listed)
            words = re.sub(r"\s+", " ", " ".join(pages)).lower()
            bad += [f"note: missing “{x}”" for x in key.get("note", []) if x.lower() not in words]
            bad += [f"note: still says “{x}”" for x in key.get("never", []) if x.lower() in words]
            bad += prove(json.loads(pg.evaluate("s=>window.__ev(s)", PROOF)), key)
            # the way it is used: the capital structure file is uploaded beside the RHP
            if not json.loads(pg.evaluate("s=>window.__ev(s)", "JSON.stringify(!!(W.offer.price))")):
                pg.evaluate("s=>window.__ev(s)", 'W.offer.price="100";deriveOffer()')
            before = json.loads(pg.evaluate("s=>window.__ev(s)", FIGS))
            for kind in ("own", "other", "lock-in"):
                n = json.loads(pg.evaluate("s=>window.__ev(s)", CHAPTER + f'("{kind}")') or "null")
                now = json.loads(pg.evaluate("s=>window.__ev(s)", FIGS))
                moved = {k: [before[k], now[k]] for k in before if before[k] != now[k]}
                if moved:
                    bad.append(f"with the {kind} capital structure file the report changes: {moved}")
                if kind == "own" and n and n["bad"]:
                    bad.append(f"its own capital structure chapter is refused: {n['t']}")
                if kind == "other" and not (n and n["bad"]):
                    bad.append(f"another company's capital structure file is not refused: {n}")
            pg.evaluate("s=>window.__ev(s)", "W.anchor={rows:[],file:''}")
            before = json.loads(pg.evaluate("s=>window.__ev(s)", FIGS))
            n = json.loads(pg.evaluate("s=>window.__ev(s)", LETTER + "(false)"))
            now = json.loads(pg.evaluate("s=>window.__ev(s)", FIGS))
            if n["rows"] < 3 or n["used"] or not n["said"] or before != now:
                bad.append(f"another company's anchor letter is not left out: {n}, {[k for k in before if before[k] != now[k]]}")
            n = json.loads(pg.evaluate("s=>window.__ev(s)", LETTER + "(true)"))
            if n["used"] != 3 or n["rows"] != 3 or any("anchor" in m for m in n["must"]):
                bad.append(f"its own anchor letter is not taken as it is: {n}")
            for words_, want in key.get("clash", []):
                t = pg.evaluate("s=>window.__ev(s)", f"W.view.thesis={json.dumps(words_)};JSON.stringify(noteClash())")
                if len(json.loads(t)) != want:
                    bad.append(f"the analyst's words “{words_[:60]}…”: {len(json.loads(t))} points raised, should be {want}")
            if names is None:
                names, wrong = json.loads(pg.evaluate("s=>window.__ev(s)", NAMES))
                print(f"names      {'OK, ' + str(names) + ' listings' if not wrong else str(len(wrong)) + ' wrong: ' + '; '.join(wrong[:12])}", flush=True)
                failed += bool(wrong)
                marks = json.loads(pg.evaluate("s=>window.__ev(s)", MARKS))
                want = [[True, m, False] for m in (True, False, None, True, False)]
                print(f"marks      {'OK' if marks == want else f'{marks}, should be {want}'}", flush=True)
                failed += marks != want
                stake = json.loads(pg.evaluate("s=>window.__ev(s)", STAKE))
                want = [[[1.2, 3.1], 4, None], [[None, None], None, 1], [[None, None], None, None]]
                print(f"stake      {'OK' if stake == want else f'{stake}, should be {want}'}", flush=True)
                failed += stake != want
                wrong = json.loads(pg.evaluate("s=>window.__ev(s)", PRICES))
                print(f"prices     {'not tried: the first document has no closing price' if wrong is None else 'OK' if not wrong else f'the second sum fails at {wrong}'}", flush=True)
                failed += bool(wrong)
                wrong = json.loads(pg.evaluate("s=>window.__ev(s)", TABLES))
                print(f"tables     {'OK' if not wrong else '; '.join(wrong)}", flush=True)
                failed += bool(wrong)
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
            again = json.loads(pg.evaluate("s=>window.__ev(s)", AGAIN))
            if again:
                bad.append(f"saved report: {again}")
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
