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
plans:D.biz.strategies,noAnchor:D.noAnchor||null,peers:W.peers.map(p=>p.name),peerKpis:Object.fromEntries((D.pkpi&&D.pkpi.latest?D.pkpi.latest.rows:[]).map(r=>[r.name,["own",0,1,2,3,4,5,6,7].map(k=>r.vals[k]??null)])),
waca:(D.cap&&D.cap.waca||[]).map(h=>[h.name,h.shares,h.cost]),oneAll:(D.one&&D.one.rows||[]).filter(o=>Math.abs(o.e)>=0.05).map(o=>o.lab),
kpis:(D.kpi&&D.kpi.rows||[]).filter(r=>!kpiDup(r)).map(r=>[r.name,r.unit||"",Object.keys(r.vals).sort().map(k=>r.vals[k])])})})()"""
# what a report rests on: the figures that must not move when a file is added, and the points the page itself wants settled
FIGS = r"""(()=>{const X=ctx(),Z=deep(X.A,X.S,X.R,X.M,X.CD),b=Z.bands.hi||{},h=holding(),q=x=>x==null||!isFinite(x)?null:+(+x).toFixed(4);
return JSON.stringify({shares:q(num(W.offer.shares)),mcap:q(b.mc),pe:q(b.pe),pre:q(num(W.offer.promPre)),post:q(num(W.offer.promPost)),group:h?[q(h.pre),q(h.post)]:null,fresh:q(num(W.offer.fresh)),repay:q(num(W.debtRepay)),
uses:(D.uses&&D.uses.objects||[]).map(o=>[o.label,o.amt??null]),scores:[q(X.R.st.value),q(X.R.lt.value)]})})()"""
PROOF = r"""(()=>JSON.stringify({ok:!!(D.shares&&D.shares.ok),by:D.shares&&D.shares.by?D.shares.by.length:0,not:D.shares&&D.shares.not||[],costs:(D.fin&&D.fin.costs||[]).length,lines:D.fin&&D.fin.proven||[],
sums:calcCheck().filter(x=>!x.ok).map(x=>`${x.l}: printed ${x.shown}, again ${x.calc}`),
  ai:(()=>{const R=aiRows(),o={n:0,own:0,blind:[]};R.forEach(r=>Object.entries(r.v).forEach(([k,x])=>{if(!x||r.calc.includes(k))return;const u=r.u==="cr"?aiUnits(r):new Set([1]);const f=[...u].find(f=>aiSame(r,x,(x/f).toFixed(4)));if(!f)return;const raw=(x/f).toFixed(4);o.n++;if(!aiSame(r,x,raw))o.own++;[x*1.05,x*2].forEach(y=>{if(aiSame(r,y,raw)&&Math.abs(y-x)>0.02&&r.u!=="cr")o.blind.push(r.l+" "+k)})}));return {n:o.n,own:o.own,blind:o.blind.slice(0,3)}})(),
  lay:(()=>{const P=[...document.querySelectorAll("#rptPrev .rep2>.rp:not(.p1)")],o=[],K=p=>[...p.children].filter(c=>!c.matches(".r-top,.r-h,.r-foot,.wm,style")),low=p=>Math.max(0,...K(p).map(c=>c.offsetTop+c.offsetHeight)),foot=p=>p.querySelector(":scope>.r-foot").offsetTop,top=p=>{const h=p.querySelector(":scope>.r-h");return h?h.offsetTop+h.offsetHeight:0},S={};
    P.forEach((p,i)=>{const n=p.querySelectorAll(".r-h").length,b=low(p);if(n!==1)o.push(`page ${i+2} carries ${n} numbered headings`);if(b>foot(p)-18)o.push(`page ${i+2} runs into its foot`);if(b<foot(p)*0.4)o.push(`page ${i+2} is nearly empty`);
      const last=K(p).pop();if(last&&last.matches("h3,.mh"))o.push(`page ${i+2} ends with a heading`);
      const t=p.querySelector(":scope>table[data-split]");if(t&&P[i-1]){const z=[...P[i-1].querySelectorAll(":scope>table")].pop();if(z&&z.tBodies[0].rows.length+t.tBodies[0].rows.length<=9)o.push(`a table of nine rows or fewer is cut between pages ${i+1} and ${i+2}`)}
      const k=p.querySelector(".r-num");if(k)(S[k.textContent]=S[k.textContent]||[]).push([i+2,b-top(p),foot(p)-26-top(p)])});
    Object.entries(S).forEach(([k,L])=>{const need=L.reduce((a,x)=>a+x[1],0)/L[0][2];if(L.length>1&&need<(L.length-1)*0.98)o.push(`section ${k} takes ${L.length} pages for ${Math.round(need*100)}% of a page`);if(L.some((x,i)=>i&&x[0]!==L[i-1][0]+1))o.push(`section ${k} is torn apart`)});
    [...document.querySelectorAll("#rptPrev .rep2>.rp")].forEach((p,i)=>{const R=p.getBoundingClientRect(),z=R.width/p.offsetWidth,lim=R.right-parseFloat(getComputedStyle(p).paddingRight)*z+2,e=[...p.querySelectorAll("td,th,p,li,h3,h4,svg,table")].find(e=>{if(e.closest(".wm"))return false;const r=e.getBoundingClientRect(),b=e.closest(".box2,.ch,.callout2");return r.width&&(r.right>lim||b&&r.right>b.getBoundingClientRect().right+1.5)});
      if(e)o.push(`page ${i+1}: “${e.textContent.trim().slice(0,40)}” sticks out to the right`)});return o})(),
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
                    bad.append(f"peers' KPI “{q}”: read {(g.get(q) or sorted(g))[:10]}, should be {x}")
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
// no total of equity at all: the whole side of the balance sheet, down to the total on the next page, proves the stake; with one line missing it does not
const b1=[...bs,row("(b) Deferred tax liabilities","100.00","80.00"),row("","1,000.00","880.00")],b2=[row("(4) Current liabilities"),row("(a) Trade payables","700.00","600.00"),row("(b) Other current liabilities","300.00","250.00"),row("","1,000.00","850.00"),row("TOTAL","7,510.90","5,750.35"),row("ASSETS"),row("Non-current assets","4,000.00","3,000.00")];
// (the sum of each group beside its heading, its lines below)
const b3=[row("(3) Non-current liabilities","1,000.00","880.00"),row("(a) Long-term borrowings","900.00","800.00"),row("(b) Deferred tax liabilities","100.00","80.00"),row("(4) Current liabilities","1,000.00","850.00"),row("(a) Trade payables","700.00","600.00"),row("(b) Other current liabilities","300.00","250.00"),row("TOTAL (I+II+III)","7,510.90","5,750.35")];
return JSON.stringify([f([[],bs,pl,bs]),f([bs,pl]),f([pl]),f([b1,b2]),f([b1,b2.filter((r,i)=>i!==2)]),f([bs.slice(0,4),b3])])})()"""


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


# the shapes that misread RHPs taught the page, each with made-up names and figures: a subsidiary's net worth, the 20% that promoters lock in,
# the parts of an object, names and figures broken over several lines, and the peers' KPIs, which are used only when the company's own
# figures in them, and the peers' revenue, are the ones already known
SHAPES = r"""(()=>{const bad=[],is=(n,a,b)=>{if(JSON.stringify(a)!==JSON.stringify(b))bad.push(n+": "+JSON.stringify(a)+", should be "+JSON.stringify(b))};
// "760 90:Name of the company | 200:Face value": the height of a line, then each cell at its left edge
const wd=s=>[...s].reduce((a,c)=>a+(/[0-9]/.test(c)?4.5:/[ ,.;:'’|ijlt()\[\]\/-]/.test(c)?2.7:/[A-Z%&MWmw]/.test(c)?6.2:4.2),0);
const pg=t=>t.trim().split("\n").map(l=>{const m=l.trim().match(/^(\d+)\s(.*)$/),C=m[2].split(" | ").map(c=>{const q=c.match(/^(\d+):(.*)$/);return {s:q[2],x0:+q[1],x1:+q[1]+wd(q[2])}});C.forEach((c,i)=>{if(i&&C[i-1].x1>c.x0-1)C[i-1].x1=c.x0-1});return {y:+m[1],fs:9,cells:C}}).sort((a,b)=>b.y-a.y);
const tx=G=>G.map(g=>g.map(r=>r.cells.map(c=>c.s).join("   ")).join("\n"));
const keep=[W.peers,W.years,D,W.kpis,W.company];try{
/* ---- net worth: the table of a subsidiary beside the company's own balance sheet ---- */
{const H="790 59:Particulars | 311:June 30, 2026 | 370:March 31, 2026 | 429:March 31, 2025 | 487:March 31, 2024",T="800 59:Restated Consolidated Statement of Assets and Liabilities (₹ in million)";
 const G=[pg(`749 99:in the future could adversely affect our business.
725 72:We acquired our Subsidiary, Sample Resorts, in December 2025. It has made losses, as set forth in the table below.
703 471:(₹ in millions)
692 118:Particulars of Sample Resorts | 264:June 30, 2026 | 336:Fiscal 2026 | 403:Fiscal 2025 | 469:Fiscal 2024
661 77:Revenue from operations | 294:89.40 | 361:93.70 | 449:- | 515:-
650 77:Net Worth | 294:48.20 | 361:46.50 | 436:0.01 | 502:0.03`),
 pg(`${T}
${H}
700 59:Equity share capital | 311:100.00 | 370:100.00 | 429:100.00 | 487:100.00
688 59:Other equity | 311:5,500.00 | 370:5,400.00 | 429:3,900.00 | 487:3,100.00
676 59:Total equity | 311:5,600.00 | 370:5,500.00 | 429:4,000.00 | 487:3,200.00
640 59:Total equity and liabilities | 311:9,100.00 | 370:9,000.00 | 429:7,000.00 | 487:6,000.00`),pg(`800 59:Restated Consolidated Statement of Profit and Loss (₹ in million)
${H}
780 59:Revenue from operations | 311:3,000.00 | 370:11,000.00 | 429:9,000.00 | 487:7,000.00
700 59:Financial charges | 311:30.00 | 370:110.00 | 429:90.00 | 487:70.00
660 59:Profit before share of profit / (loss) of associates and tax | 311:210.00 | 370:800.00 | 429:600.00 | 487:400.00`)];
 const F=extractFinancialsGrid(G,tx(G),{});is("net worth is the company's, not a subsidiary's",F.rows.map(r=>r.nw),[320,400,550]);is("financial charges are finance costs",F.rows.map(r=>r.fin),[7,9,11]);is("profit before associates and tax, when it is the only line",F.rows.map(r=>r.pbt),[40,60,80])}
/* ---- borrowings: the balance sheet under the title "Statements of Assets and Liabilities", never the table that moves from an opening to a closing balance;
        a profit line whose name breaks before "exceptional items" is no exceptional item, and the charge is the gap between the two profit lines ---- */
{const H="790 59:Particulars | 311:March 31, 2026 | 391:March 31, 2025 | 471:March 31, 2024";
 const G=[pg(`800 59:Restated Consolidated Summary Statements of Assets and Liabilities (Rs. in Millions)
${H}
740 59:Equity share capital | 311:100.00 | 391:100.00 | 471:100.00
730 59:Other equity | 311:9,900.00 | 391:7,900.00 | 471:6,900.00
720 59:Total equity (D) | 311:10,000.00 | 391:8,000.00 | 471:7,000.00
700 59:Non-current liabilities
690 59:Borrowings | 311:700.00 | 391:2,500.00 | 471:1,900.00
680 59:Total non-current liabilities (E) | 311:700.00 | 391:2,500.00 | 471:1,900.00
670 59:Current liabilities
660 59:Borrowings | 311:3,200.00 | 391:2,900.00 | 471:500.00
650 59:Total equity and liabilities (H) | 311:15,000.00 | 391:14,000.00 | 471:12,000.00`),pg(`800 59:Restated Consolidated Summary Statement of Profit and Loss (Rs. in Millions)
${H}
780 59:Revenue from operations | 311:9,000.00 | 391:8,000.00 | 471:7,000.00
770 59:Finance costs | 311:250.00 | 391:160.00 | 471:70.00
760 59:Depreciation and amortisation expense | 311:530.00 | 391:430.00 | 471:380.00
740 59:Profit before tax and share of profit/(loss) of the joint venture,
732 59:exceptional items (C)=(A-B) | 311:1,600.00 | 391:1,500.00 | 471:1,300.00
724 59:Share of profit / (loss) of Joint venture (D) | 311:- | 391:- | 471:-
716 59:Profit before tax and exceptional items (E= (C+D)) | 311:1,600.00 | 391:1,500.00 | 471:1,300.00
708 59:Exceptional items (F)
700 59:Impact of the new wages code | 311:90.00 | 391:- | 471:-
690 59:Profit before tax for the year (G=(E-F)) | 311:1,510.00 | 391:1,500.00 | 471:1,300.00
670 59:Profit for the year (I= (G-H)) | 311:1,100.00 | 391:1,000.00 | 471:900.00
50 59:The notes form part of this statement.
40 59:As the wages code took effect, the Group recognised an exceptional cost of Rs. 90.00 million towards gratuity and leave encashment. 318`),pg(`800 59:Restated Consolidated Summary Statement of Cash Flows
780 59:Reconciliation of liabilities arising from financing activities
770 312:Opening | 373:Cash | 435:Non Cash | 504:Closing
766 59:March 31, 2026
762 313:balance | 372:Flows | 436:Changes | 503:Balance
750 59:Long-term borrowings | 311:2,500.00 | 380:(1,800.00) | 440:- | 510:700.00
740 59:Total borrowings | 311:5,400.00 | 380:(1,549.00) | 440:49.00 | 510:3,900.00`)];
 const P=tx(G),F=extractFinancialsGrid(G,P,{}),O=oneTime(F,null,P);is("borrowings from the balance sheet",F.rows.map(r=>r.debt),[240,540,390]);is("one-time charge from the two profit lines",O&&O.rows.map(o=>[o.lab,o.e,o.pbt,o.pbe]),[["FY26",-9,151,160]]);
 is("no page number after the RHP's own words",O&&/encashment\.$/.test(O.rows[0].why||""),true);
 is("a table from opening to closing balance",[moveTable(["balance Flows Changes Balance","March 31, 2026","Opening Cash Non Cash Closing"]),moveTable(["Particulars March 31, 2026 March 31, 2025"]),moveTable(["Opening stock Closing stock"])],[true,false,false])}
/* ---- the report's words: a KPI's unit, counts without decimals, what a supplier's share is a share of, amounts below zero ---- */
{const k=(name,unit,...v)=>{const r=kpiShow({name,unit,vals:{FY25:v[0],FY26:v[1]}},["FY25","FY26"]);return [r.n,r.u,...r.c]};
 is("a unit at the end of a KPI's name",[k("Installed Capacity MVA p.a","","8,500.00","9,000.00"),k("Net Debt/ EBITDA (times)","times","1.37","2.51"),k("Number of API DMFs","Number","64.00","66.00"),k("Net Working Capital Days","","20","132"),k("Sales Volume (kHL)","","5,216.15","5,880.62")],
  [["Installed Capacity","MVA p.a.","8,500","9,000"],["Net Debt/ EBITDA","times","1.37","2.51"],["Number of API DMFs","number","64","66"],["Net Working Capital Days","","20","132"],["Sales Volume","kHL","5,216.15","5,880.62"]]);
 const f=t=>{D={per:{supp10:{text:t}}};return suppOf("supp10")};is("what the suppliers' share is a share of",[f("Our top ten suppliers accounted for 25.50% and 18.41% of our total expenses in Fiscals 2026 and 2025"),f("Our top 10 suppliers contributed 46.91% and 59.35% of our Raw Material Cost"),f("Purchases from our top ten suppliers were 70% and 74% of our total purchases")],["total expenses","material costs","purchases"]);
 const PF=x=>{const r=periodFacts([x],{},{years:[2025,2026],rows:[{rev:15},{rev:20}]},null);return r&&r.supp10?[r.supp10.vals.FY26,r.supp10.vals.FY25]:null};
 is("foreign suppliers among the top ten are not the top ten",PF("Purchases from foreign suppliers among our top ten suppliers accounted for 89.37% and 87.82% of our total purchases in Fiscal 2026 and Fiscal 2025. Our top ten suppliers accounted for 95.82% and 92.83% of our total purchases in Fiscal 2026 and Fiscal 2025."),[95.82,92.83]);D=keep[2]}
/* ---- promoters: the holding after the issue from its own column, never the 20% they lock in ---- */
{const A=pg(`301 72:5. | 90:Details of the shareholding of our Promoters and members of the Promoter Group is as below:
231 397:Post- Offer Equity Share
225 236:Pre- Offer Equity Share capital
208 86:Sr. | 145:Name of the | 243:No. of Equity | 322:% of paid- | 392:No. of Equity | 471:% of paid-
161 78:Promoters:
149 86:1. | 117:Asha Sample | 251:98,61,000 | 334:43.15 | 401:98,58,850 | 482:34.45
137 86:2. | 117:Ravi Sample | 251:86,76,474 | 334:37.96 | 401:73,13,474 | 482:25.56
77 78:Total (A) | 247:1,85,37,474 | 334:81.11 | 397:1,71,72,324 | 482:60.01
15 470:Page 108`),B=pg(`760 397:Post- Offer Equity Share
754 236:Pre- Offer Equity Share capital
690 78:Promoters Group:
678 87:1. | 117:Lata Sample | 266:60 | 324:Negligible | 416:60 | 472:Negligible
666 78:Total (B) | 266:60 | 324:Negligible | 416:60 | 472:Negligible
654 78:Total (A+B) | 247:1,85,37,534 | 334:81.11 | 397:1,71,72,384 | 482:60.01`),G=[A,B],P=tx(G);
 const e=extractPromoter(P,{capital:{start:1,end:2}})||{},s=promSub(P,{capital:{start:1,end:2}})||{};is("promoters before and after the issue",[e.pre,e.post],[81.11,60.01]);is("a group of one small holder, on the next page",[s.a&&s.a.pct,s.a&&s.a.post,s.b&&s.b.sh],[81.11,60.01,60]);
 const L=["Shareholding of our Promoters\nName Shares %\nAsha Sample 98,61,000 43.15\nTotal (A) 1,85,37,474 81.11 [●] [●]\nPromoters’ Contribution of 20% of the post-Offer Equity Share capital of our Company shall be locked in for three years."];const l=extractPromoter(L,{capital:{start:1,end:1}})||{};is("the 20% locked in is not the holding after the issue",[l.pre,l.post??null],[81.11,null])}
/* ---- use of the money: the parts of an object are not objects ---- */
{const G=[pg(`437 72:Utilization of Net Proceeds
414 72:The Net Proceeds are proposed to be utilized by our Company as follows:
391 78:S. No. | 257:Particulars | 458:Total estimated
381 473:amount
371 463:(in ₹ million)
360 92:1. | 111:Part-financing the expansion of our existing | 493:600.00
349 111:properties
338 111:Of which:
328 96:a. Lakeside Project | 498:100.00
317 96:b. Hillside Project | 493:500.00
306 92:2. | 111:Repayment of certain borrowings availed by our Company | 493:300.00
145 92:3. | 111:Funding unidentified acquisitions and general corporate purposes | 506:[●]
134 78:Net Proceeds | 506:[●]`)];
 const U=extractObjects(tx(G),{objects:{start:1,end:1}},false,G);is("objects and their parts",(U&&U.objects||[]).map(o=>[o.amt,o.tbd]),[[60,false],[30,false],[null,true]])}
/* ---- names that run over several lines around their figures ---- */
const F0={name:{v:"SAMPLE BUILDSPACE LIMITED"}};
{const G=[pg(`780 90:Comparison of accounting ratios with listed industry peers
760 90:Name of the company | 200:Face value | 260:P/E | 310:EPS (Basic) | 380:RoNW (%) | 440:NAV
740 90:Sample Buildspace Limited | 205:10 | 262:[●] | 315:9.20 | 385:25.10% | 445:36.70
722 90:Listed Peers
705 90:Garnet Construction
694 90:and Engineering | 205:5 | 262:24.10 | 315:8.10 | 385:20.10% | 445:40.20
683 90:Limited**
666 90:Amber
655 90:Contracts (India) | 205:2 | 262:31.20 | 315:30.12 | 385:11.30% | 445:267.11
644 90:Limited**
628 90:C. D. Kamath &
617 90:Sons Ltd.** | 205:1 | 262:55.17 | 315:1.20 | 385:5.10% | 445:23.55
600 90:Globe Civil
589 90:Projects Limited** | 205:10 | 262:18.33 | 315:4.02 | 385:22.30% | 445:18.03
560 90:Highest | 262:55.17
548 90:Lowest | 262:18.33
536 90:Average | 262:32.20`)];const R=peersFromDoc(G,tx(G),{basis:{start:1,end:1}},F0);is("peers whose names run over three lines",R.rows.map(r=>[r.name.replace(/\s+(?:Limited|Ltd\.?)$/,""),+r.pe]),[["Garnet Construction and Engineering",24.1],["Amber Contracts (India)",31.2],["C. D. Kamath & Sons",55.17],["Globe Civil Projects",18.33]])}
is("words that head a row are no company",["Highest","Lowest","Average","Industry Composite","Decembe for Fiscal","Peer Group","Total","NAV per share"].filter(n=>!badPeerName(n)),[]);
is("companies that begin with such a word",["Total Transport Systems Limited","High Energy Batteries (India) Limited","Source Natural Foods and Herbal Supplements Limited"].filter(n=>badPeerName(n)),[]);
/* ---- what the holders paid: "Negligible", names over two lines, and never the face value of the share ---- */
{const G=[pg(`700 90:Weighted average cost of acquisition of Equity Shares of our Promoters and the Selling Shareholders
680 90:The weighted average cost of acquisition of Equity Shares of our Promoters and the Selling Shareholders is as follows:
660 100:Name | 260:Number of Equity Shares of | 420:Weighted average cost of
650 260:face value of ₹ 5 each held | 420:acquisition per Equity Share (in ₹)
630 100:Vikramkumar Bishwas
619 100:Sample | 270:45,512,400 | 450:Negligible
603 100:Manjari Vikramkumar
592 100:Sample | 275:9,032,100 | 450:2.50
576 100:Rahul Vikram Sample | 270:12,746,600 | 450:Nil
560 90:As certified by the auditors by their certificate.`)],P=tx(G),C=extractCapStructure(P,1,1)||{};
 is("what holders paid",(wacaGrid(G,P,C,{capital:{start:1,end:1}})||[]).filter(r=>r.ok).map(r=>[r.name,r.shares,r.cost,r.neg?1:0]),[["Vikramkumar Bishwas Sample",45512400,0,1],["Manjari Vikramkumar Sample",9032100,2.5,0],["Rahul Vikram Sample",12746600,0,0]])}
/* ---- the peers' KPIs: read by the place of every figure, used only when the company's own figures and the peers' revenue agree ---- */
const S1={basis:{start:1,end:2}},yr=(l,o)=>({label:l,rev:"",ebitda:"",dep:"",fin:"",pat:"",nw:"",debt:"",cash:"",cfo:"",cfi:"",cff:"",capex:"",...o}),peer=(name,rev)=>({name,rev:rev||"",growth:"",gm:"",ebm:"",patm:"",roe:"",roce:"",de:"",pe:"",evE:"",mcap:"",src:""});
D={fin:{pick:{}}};W.years=[yr("FY24",{rev:300,ebitda:30,pat:12,nw:80,debt:50}),yr("FY25",{rev:400,ebitda:48,pat:20,nw:120,debt:60}),yr("FY26",{rev:500,ebitda:65,pat:32.5,nw:150,debt:60})];
const kp=(G,F,peers)=>{W.peers=peers;return bestPeerKpis(G,tx(G),S1,F,W.peers)},row=(K,n)=>{const r=K&&K.latest&&K.latest.rows.find(r=>r.name===n);return r?[r.unit,r.vals.own??null,...W.peers.map((p,i)=>r.vals[i]??null)]:null};
// a block of years for every company, the unit cut in two ("in ₹" above, "Mn." below), and a part-year for the company alone
const U=(o,p,q)=>pg(`485 88:8. | 122:Comparison of our KPI with Listed Industry Peers
462 156:Particular | 240:Unit | 343:Sample Pharma Limited | 533:Alpha Nitrite Limited | 687:Beta Texchem Limited
446 332:As at end for Fiscal/ period | 526:As at end for Fiscal/ period | 678:As at end for Fiscal/ period
430 275:Three-months | 343:Fiscal 2026 | 401:Fiscal 2025 | 464:Fiscal | 513:Fiscal | 563:Fiscal | 606:Fiscal 2024 | 669:Fiscal | 718:Fiscal | 769:Fiscal
420 277:period ended | 466:2024 | 516:2026 | 565:2025 | 671:2026 | 721:2025 | 771:2024
409 276:June 30, 2026
368 128:Revenue From | 234:in ₹
363 293:1,400.00 | 352:${o[0]} | 409:4,000.00 | 458:3,000.00 | 508:${p[0]} | 558:41,000.00 | 614:38,000.00 | 662:${q[0]} | 714:22,000.00 | 763:15,000.00
358 128:Operations | 234:Mn.
347 234:in ₹
342 128:EBITDA | 304:190.00 | 363:${o[1]} | 420:480.00 | 470:300.00 | 513:${p[1]} | 558:5,900.00 | 614:5,100.00 | 664:${q[1]} | 725:860.00 | 775:580.00
336 234:Mn.
323 128:EBITDA Margin | 234:in % | 313:13.57 | 372:${o[2]} | 429:12.00 | 479:10.00 | 524:${p[2]} | 574:14.39 | 630:13.42 | 672:${q[2]} | 734:3.91 | 784:3.87
309 234:in ₹
304 128:PAT | 304:95.00 | 363:${o[3]} | 420:200.00 | 470:120.00 | 513:${p[3]} | 562:3,300.00 | 619:2,700.00 | 668:${q[3]} | 725:480.00 | 775:300.00
299 234:Mn.
255 128:Return on Capital
250 234:in % | 313:8.98 | 368:${o[4]} | 425:12.54 | 474:14.05 | 524:${p[4]} | 574:14.31 | 630:21.98 | 670:${q[4]} | 734:18.30 | 779:19.04
245 128:Employed
233 234:In
228 128:Debt to Equity Ratio | 313:0.41 | 372:0.40 | 429:0.50 | 479:0.63 | 528:0.28 | 578:0.23 | 635:0.06 | 672:1.71 | 734:1.23 | 784:1.54
223 234:Times
37 429:214`),Fu={name:{v:"SAMPLE PHARMA LIMITED"}},own=["5,000.00","650.00","13.00","325.00","19.05"],al=["44,000.00","6,400.00","14.55","3,600.00","10.43"],be=["27,000.00","1,300.00","4.81","770.00","12.76"];
{const K=kp([U(own,al,be)],Fu,[peer("Alpha Nitrite Limited",4400),peer("Beta Texchem Limited",2700)]);is("KPIs in a block of years for every company",[row(K,"Revenue From Operations"),row(K,"EBITDA"),row(K,"EBITDA Margin"),row(K,"Return on Capital Employed"),row(K,"Debt to Equity Ratio"),K&&K.latest&&K.latest.yr],
  [["₹ million","5,000.00","44,000.00","27,000.00"],["₹ million","650.00","6,400.00","1,300.00"],["%","13.00","14.55","4.81"],["%","19.05","10.43","12.76"],["x","0.40","0.28","1.71"],2026]);
 // the same table with the companies' figures in one another's place
 const X=kp([U(al,be,own)],Fu,[peer("Alpha Nitrite Limited",4400),peer("Beta Texchem Limited",2700)]);is("a table that contradicts the company's own figures is left out",X&&X.latest?X.latest.rows.length:X,{out:1})}
// one year to a table, names of up to nine lines, a KPI's name over several lines with its figures beside the first
{const G=[pg(`489 72:As at, and for the financial year ended, March 31, 2026
467 243:As at, and for the financial year ended, March 31, 2026
456 436:Lotus
446 433:Palaces
435 242:The | 430:Hotels & | 482:Ashoka
430 188:Hotel | 384:Mango
425 237:Bharat | 293:RTC | 433:Resorts | 477:Surya
420 93:KPI | 143:Unit | 190:Sample | 341:OIH | 389:Tree
414 238:Hotels | 288:Hotels | 430:(formerly | 488:Park
409 184:Towers | 334:Limited | 386:Hotels
404 231:Company | 285:Limited | 429:known as | 485:Hotels
399 183:Limited | 383:Limited
394 235:Limited | 431:“Castle | 482:Limited
383 427:Mysore
373 429:Limited”)
362 78:Financial
352 78:Metrics
341 78:Revenue | 135:₹ million | 187:5,000.00 | 235:96,800.00 | 284:41,300.00 | 332:29,300.00 | 381:14,400.00 | 430:15,200.00 | 486:7,000.00
331 78:from
321 78:operations
310 78:Revenue | 148:% | 198:25.00 | 251:16.25 | 299:16.28 | 352:7.16 | 396:12.32 | 446:17.43 | 498:12.01
299 78:growth
289 78:Revenue | 135:₹ million | 194:522.60 | 235:28,200.00 | 284:15,300.00 | 332:10,900.00 | 385:2,700.00 | 435:5,400.00 | 486:3,000.00
278 78:from food &
268 78:beverages
215 78:EBITDA | 135:₹ million | 194:650.00 | 235:34,700.00 | 284:14,200.00 | 332:11,800.00 | 385:6,900.00 | 435:8,100.00 | 486:2,100.00
204 78:EBITDA | 148:% | 198:13.00 | 251:35.85 | 299:34.38 | 348:40.27 | 396:47.92 | 446:53.29 | 498:30.00
194 78:margin
38 290:163`)];const K=kp(G,{name:{v:"HOTEL SAMPLE TOWERS LIMITED"}},["The Bharat Hotels Company Limited","RTC Hotels Limited","OIH Limited","Mango Tree Hotels Limited","Lotus Palaces Hotels & Resorts Limited","Ashoka Surya Park Hotels Limited"].map((n,i)=>peer(n,[9680,4130,2930,1440,1520,700][i])));
 is("KPIs under names of up to nine lines",[row(K,"Revenue from operations"),row(K,"Revenue growth"),row(K,"Revenue from food & beverages"),row(K,"EBITDA margin")],[["₹ million","5,000.00","96,800.00","41,300.00","29,300.00","14,400.00","15,200.00","7,000.00"],["%","25.00","16.25","16.28","7.16","12.32","17.43","12.01"],["₹ million","522.60","28,200.00","15,300.00","10,900.00","2,700.00","5,400.00","3,000.00"],["%","13.00","35.85","34.38","40.27","47.92","53.29","30.00"]])}
// sixteen columns, and figures broken over two lines ("4,40,00" / "0.00")
{const c=[121,166,210,254,299,343,387,431],hd=c.map((x,i)=>`${x}:${[["2026","2025","2024"][i%4-1]||"June 30, 2026"][0]}`).join(" | ");
 const G=[pg(`503 390:(₹ in Lakhs)
487 157:Sample Rubber Limited | 356:Kaveri Tyres Limited
477 121:For the | 299:For the
467 121:Period | 166:Fiscal | 210:Fiscal | 254:Fiscal | 299:Period | 343:Fiscal | 387:Fiscal | 431:Fiscal
457 20:Particulars | 121:Ended | 299:Ended
453 166:2026 | 210:2025 | 254:2024 | 343:2026 | 387:2025 | 431:2024
448 121:June 30, | 299:June 30,
438 121:2026 | 299:2026
428 166:50,000. | 210:40,000. | 299:1,31,800. | 343:4,40,00 | 387:4,10,00 | 431:3,80,00
423 20:Revenue from Operations | 121:14,000.00 | 254:30,000.00
418 166:00 | 210:00 | 299:00 | 343:0.00 | 387:0.00 | 431:0.00
403 20:EBITDA | 121:1,900.00 | 166:6,500.00 | 210:4,800.00 | 254:3,000.00 | 299:19,000.00 | 343:64,000.00 | 387:59,000.00 | 431:51,000.00
383 20:PAT | 121:950.00 | 166:3,250.00 | 210:2,000.00 | 254:1,200.00 | 299:9,400.00 | 343:36,000.00 | 387:33,000.00 | 431:27,000.00
363 20:EBITDA Margin | 121:13.57% | 166:13.00% | 210:12.00% | 254:10.00% | 299:14.42% | 343:14.55% | 387:14.39% | 431:13.42%
346 20:Return on Capital
341 121:4.34% | 166:15.41% | 210:18.22% | 254:9.65% | 299:NA | 343:19.90% | 387:13.67% | 431:18.90%
336 20:Employed`)];const K=kp(G,{name:{v:"SAMPLE RUBBER LIMITED"}},[peer("Kaveri Tyres Limited",4400)]);
 is("figures broken over two lines",[row(K,"Revenue from Operations"),row(K,"PAT"),row(K,"Return on Capital Employed")],[["₹ lakh","50,000.00","4,40,000.00"],["₹ lakh","3,250.00","36,000.00"],["%","15.41%","19.90%"]])}
/* ---- a listed company that the RHP's own comparison names is not left out in silence; a foreign or a private one is no peer ---- */
{const sym=Object.keys(SITE&&SITE.fund&&SITE.fund.items||{})[0],n=sym?SITE.fund.items[sym].n:null;if(n){W.peers=[peer("Alpha Nitrite Limited")];const PK={miss:[{n,p:7},{n:"Sample Overseas Holdings Inc Limited",p:7},{n:"Sample Private Limited",p:7}]};is("a missed peer",[missedPeers(PK).map(z=>z.n),addMissed(PK),W.peers.length],[[n],1,2])}}
/* ---- two names run into one are found out, whatever listed company one half of them is; a slip of the pen in the document is not ---- */
is("names run into one",["Star Business Finance SBFC Finance Limited","Sons Ltd. Globe Civil","Finance Limited SBFC Finance"].filter(n=>listedAs(n)!==false),[]);
is("names spelled a little differently",["Aparmeya Engineering Limited","Dharmraj Crop Guard Ltd","Garuda Construction","Dr. Reddy’s Laboratories Limited"].filter(n=>listedAs(n)!==true),[]);
{const T=keep[2],n="Sons Ltd. Globe Civil";if(T&&T.prom){D={...T,peerImport:{page:9,rows:[{name:n}]},prom:{...T.prom,post:T.prom.pre-60},pkpi:null};W.peers=[peer(n)];W.years=keep[1];const q=W.offer.promPost;W.offer.promPost=D.prom.post;const M=mustFix().map(m=>m.t);W.offer.promPost=q;
 is("both are said before the report leaves",[M.some(t=>t.includes(n)),promPostCalc()?M.some(t=>/share counts give/.test(t)):true],[true,true])}}
/* ---- the name on the cover with a page number glued to it, and in a sentence ---- */
is("the name with a page number glued to it",[(extractFacts([`RED HERRING PROSPECTUS\nSAMPLE CABLES LIMITED24\nCorporate Identity Number: U31300DL2005PLC138822\nOur Company was incorporated as a private limited company`,""],{})||{name:{}}).name.v],["Sample Cables Limited"]);
is("a long name loses whole words",[cutWords("Transformers & Rectifiers (India)",40),kpLab("Operating Cash Flows before Working Capital Changes (₹ cr, FY26)",62)],["Transformers & Rectifiers (India)","Operating Cash Flows before Working Capital… (₹ cr, FY26)"]);
const F0N={name:{v:"SAMPLE BUILDSPACE LIMITED"}};
/* ---- uses of the money: a name that goes on under its amount, "a." alone in its cell, and an issue whose one object has no amount ---- */
{const G=[pg(`500 72:The Net Proceeds are proposed to be utilised in accordance with the details provided in the table below:
480 78:Sr. No. | 150:Particulars | 440:Amount
470 432:(₹ in lakhs)
455 82:1. | 111:Funding capital expenditure towards development of Asha | 440:4,000.00
444 111:Corporate House at Moje Sample, Surat, Gujarat
428 82:2. | 111:Repayment of certain borrowings availed by our Company | 440:1,500.00
412 82:3. | 111:General Corporate Purposes(1) | 446:[●]
396 111:Net Proceeds | 446:[●]`)];
 const U=extractObjects(tx(G),{objects:{start:1,end:1}},false,G);is("an object's name goes on below its amount",(U&&U.objects||[]).map(o=>[o.label,o.amt]),[["Funding capital expenditure towards development of Asha Corporate House at Moje Sample, Surat, Gujarat",40],["Repayment of certain borrowings availed by our Company",15],["General Corporate Purposes",null]])}
{const G=[pg(`500 72:The Net Proceeds are proposed to be utilised in accordance with the details provided in the table below:
480 78:Sr. No. | 150:Particulars | 440:Amount (₹ in million)
455 82:1. | 111:Funding capital expenditure for expansion of our facilities | 440:5,098.51
440 82:a. | 111:Expansion of the Pune facility | 440:938.74
425 82:b. | 111:New facility at Baddi | 440:4,159.77
410 82:2. | 111:Repayment of certain borrowings availed by our Company | 440:1,500.00
395 82:3. | 111:General corporate purposes | 446:[●]`)];
 const U=extractObjects(tx(G),{objects:{start:1,end:1}},false,G);is("parts whose letter stands in a cell of its own",(U&&U.objects||[]).map(o=>o.amt),[509.85,150,null])}
{const T=[`OBJECTS OF THE OFFER
The Offer comprises a Fresh Issue of up to 90,000,000 Equity Shares aggregating up to ₹ 9,000.00 million and an Offer for Sale.
Our Company proposes to utilise the Net Proceeds from the Fresh Issue towards augmenting our capital base to meet our future capital requirements arising out of the growth of our business and assets (referred to herein as the “Objects”).
Particulars   As at March 31, 2026
Loan assets   21,868.80
General corporate purposes   [●]
Tier I capital   18,400.20`];
 const U=extractObjects(T,{objects:{start:1,end:1}},false,null)||{objects:[]};is("some amount is read from this page",U.objects.some(o=>o.amt>900),true);const V=extractObjects(T,{objects:{start:1,end:1}},false,null,900)||{};is("no object costs more than the whole issue",V.objects,[]);
 const Q=objectsFromText(T);is("the object named in a sentence",Q&&(Q.objects||Q).map?(Q.objects||Q).map(o=>o.label):Q,["Augmenting our capital base to meet our future capital requirements arising out of the growth of our business and assets"])}
/* ---- dates: a footnote mark between the day and the year, and a timetable that runs over the page ---- */
{const a=`An indicative timetable in respect of the Offer is set out below:
BID/OFFER OPENS ON   Friday, December 4,
(1)
2026
BID/OFFER CLOSES ON   Tuesday, December 8,
(2)
2026
Finalisation of Basis of Allotment with the Designated Stock Exchange   On   or   about
Wednesday, December
9, 2026
396`,b=`Initiation of refunds (if any, for Anchor Investors)/unblocking of funds from ASBA Account   On or about Thursday,
December 10, 2026
Credit of Equity Shares to dematerialized accounts of Allottees   On or about Thursday,
December 10, 2026
Commencement of trading of the Equity Shares on the Stock Exchanges   On or about Friday,
December 11, 2026`;
 const B=bidDates(["",a,b],parseDate("November 28, 2026")),R=rhpDates(["",a,b]);is("a footnote mark before the year",B&&[B.open.v,B.close.v],["December 4, 2026","December 8, 2026"]);is("a timetable over two pages",R&&[R.allot,R.credit,R.list],["December 9, 2026","December 10, 2026","December 11, 2026"])}
/* ---- one peer printed as "… Ltd" and as "… Limited" ---- */
{const k0=peersFromDoc0;try{peersFromDoc0=()=>({page:1,rows:[{name:"Garnet Civil Projects Ltd",pe:24.1},{name:"Opal Construction Limited",pe:12},{name:"Garnet Civil Projects Limited",pe:24.1,nav:40.2}]});
 is("one peer, one row",peersFromDoc([],[],{},F0N).rows.map(r=>[r.name,r.pe,r.nav??null]),[["Garnet Civil Projects Limited",24.1,40.2],["Opal Construction Limited",12,null]])}finally{peersFromDoc0=k0}}
/* ---- the company's own KPIs: names that run over lines, a unit in its own column or in the label, the serial number, and none from the comparison with its peers ---- */
{W.years=[{label:"FY24",rev:80,pat:8,ebitda:12,nw:40},{label:"FY25",rev:100,pat:10,ebitda:15,nw:50},{label:"FY26",rev:120,pat:12,ebitda:18,nw:62}];W.peers=[{name:"Garnet Construction and Engineering Limited",rev:300},{name:"Opal Finance Limited",rev:200}];W.company="Sample Buildspace Limited";
 const G=[pg(`800 72:Key Performance Indicators of our Company
785 72:S. No. | 100:Particulars | 290:Unit | 340:Fiscal 2026 | 410:Fiscal 2025 | 480:Fiscal 2024
770 72:1 | 100:Revenue from operations | 290:₹ million | 340:1,200.00 | 410:1,000.00 | 480:800.00
755 72:2 | 100:EBITDA | 290:₹ million | 340:180.00 | 410:150.00 | 480:120.00
740 72:3 | 100:Profit after tax | 290:₹ million | 340:120.00 | 410:100.00 | 480:80.00
725 72:4 | 100:Net debt to
716 290:times | 340:1.10 | 410:1.45 | 480:1.72
707 100:EBITDA
692 72:5 | 100:Order book | 290:₹ million | 340:2,450.00 | 410:1,900.00 | 480:1,500.00
677 72:6 | 100:Number of projects | 290:Number | 340:42 | 410:36 | 480:31`),pg(`800 72:Comparison of our key performance indicators with our listed industry peers
785 72:Opal Finance Limited
770 72:Particulars | 340:Fiscal 2026 | 410:Fiscal 2025 | 480:Fiscal 2024
755 72:Profit for the year | 340:2,201.90 | 410:1,910.40 | 480:1,650.10
740 72:Gross stage 3 ratio | 340:2.10% | 410:2.40% | 480:2.90%
725 72:Net stage 3 ratio | 340:0.80% | 410:0.90% | 480:1.10%`)];
 const K=extractKPIs(G,tx(G),{basis:{start:1,end:2}},F0N,W.peers);is("own KPIs, none of a peer's",K&&K.rows.map(r=>[r.name,r.unit,r.vals.FY26]),[["Revenue from operations","₹ million","1,200.00"],["EBITDA","₹ million","180.00"],["Profit after tax","₹ million","120.00"],["Net debt to EBITDA","x","1.10"],["Order book","₹ million","2,450.00"],["Number of projects","","42"]])}
/* ---- the peers' KPIs: company names over their blocks of years at two heights ---- */
{const G=[pg(`800 72:Comparison of KPIs with listed industry peers
775 190:Sample | 310:Garnet Construction
770 430:Opal Finance Limited
765 180:Buildspace Limited | 305:and Engineering Limited
755 72:Particulars | 170:FY 2026 | 210:FY 2025 | 250:FY 2024 | 300:FY 2026 | 340:FY 2025 | 380:FY 2024 | 430:FY 2026 | 470:FY 2025 | 510:FY 2024
740 72:Revenue | 170:1,200.00 | 210:1,000.00 | 250:800.00 | 300:3,000.00 | 340:2,700.00 | 380:2,500.00 | 430:2,000.00 | 470:1,800.00 | 510:1,700.00
725 72:EBITDA margin (%) | 177:15.00 | 217:14.00 | 257:13.10 | 307:12.50 | 347:12.10 | 387:11.80 | 437:18.20 | 477:17.90 | 517:17.10
710 72:Return on equity (%) | 177:21.40 | 217:20.10 | 257:19.50 | 307:14.10 | 347:13.50 | 387:12.90 | 437:16.90 | 477:16.20 | 517:15.10
695 72:Order book | 170:2,450.00 | 210:1,900.00 | 250:1,500.00 | 300:8,100.00 | 340:7,300.00 | 380:6,900.00 | 430:5,300.00 | 470:5,100.00 | 510:4,900.00`)];
 const T=(kpiGeo(G,tx(G),{basis:{start:1,end:1}},F0N,W.peers)||{}).T;is("company names at two heights",T&&T.length&&T[0].map.map(m=>[m.id,m.j]),[["own",0],["own",1],["own",2],[0,3],[0,4],[0,5],[1,6],[1,7],[1,8]])}
/* ---- the face value the capital table proves, and a strength without its sub-bullets ---- */
{const F={fv:{v:100,page:1}},T=["FACE VALUE OF ₹ 100 EACH",`Sr. No. Particulars Aggregate value at face value (₹ in lakhs)
B. Issued, Subscribed and Paid-up Equity Share Capital before the Offer
1,50,00,000 Equity Shares of face value of ₹ 10 each   1,500.00   -
C. Present Offer in terms of this Red Herring Prospectus`];provenFv(F,T,{capital:{start:2,end:2}});is("a face value proven by the share count",[F.fv.v,F.fv.page],[10,2]);
 const Q=qualFactors([`Qualitative factors
Some of the qualitative factors which form the basis for computing the Offer Price are:
• Leading maker of sample cables with a wide product range
o Largest maker of sample cables in the west of India
• Two integrated plants o One in Pune, one in Surat
• Experienced promoters and management team
Quantitative factors`],{basis:{start:1,end:1}});is("strengths without their sub-bullets",Q&&Q.list,["Leading maker of sample cables with a wide product range","Two integrated plants","Experienced promoters and management team"])}
/* ---- the plans under "Our Strategies": headings over two lines, one that ends with a full stop, a sub-heading, and the end of the chapter ---- */
{const T=`700 54:OUR STRATEGIES
677 54:Capturing market opportunities in the growing sample industry and increasing our share in value added
665 54:products by enhancing our capacities.
642 54:In India, the sample industry has grown steadily, and demand for our products follows the demand of our end
630 54:customers in the sectors that they serve.
607 54:Increasing market share in our existing appliances business
584 54:1. Home appliances
561 54:We have added three products in this category in the last two years, and we intend to add more of them in the
549 54:next years, as our customers ask for them.
526 54:Product-led growth
503 54:The table below sets forth the products that we have introduced in the last three years, and the revenue that
491 54:each of them has brought.
468 54:Focus on deleveraging
445 54:We intend to repay certain borrowings out of the proceeds of the Offer, which will reduce our finance costs.
422 54:DESCRIPTION OF OUR BUSINESS
399 54:Expanding dealer network
376 54:We sell our products through a network of dealers across fourteen states, and through our own website as well.`;
 const G=[pg(T)],H=stratHeads(G,{business:{start:1,end:1}});is("plans, each with its whole heading",H&&H.list.map(h=>h.t),["Capturing market opportunities in the growing sample industry and increasing our share in value added products by enhancing our capacities","Increasing market share in our existing appliances business","Focus on deleveraging"])}
/* ---- what holders paid: a group's heading is no part of a name, a footnote glued to a figure, and a row that can't be read stays apart from the one above ---- */
{const G=[pg(`740 72:Weighted average cost of acquisition of the Promoters and the Selling Shareholders
720 72:Name | 300:Number of Equity Shares | 420:Average cost of acquisition
709 420:per Equity Share (in ₹)
690 72:Individual Selling Shareholder
675 72:Vidya Sample | 300:1,50,000 | 420:12.50
660 72:Investor Selling Shareholders
645 72:Eight Lakes Ventures India III LP | 300:12,34,567 | 420:101.20
630 72:Opal Finance Limited | 300:2,34,567(3) | 420:see note
615 72:Garnet Growth Fund | 300:4,50,000(3) | 420:95.10(4)
600 72:Ravi Sample | 300:5,00,000 | 420:3.10`)];
 const L=wacaGrid(G,tx(G),{},{capital:{start:1,end:1}});is("holders and what they paid",L&&L.map(r=>[r.name,r.shares,r.cost]),[["Vidya Sample",150000,12.5],["Eight Lakes Ventures India III LP",1234567,101.2],["Garnet Growth Fund",450000,95.1],["Ravi Sample",500000,3.1]])}
/* ---- who sells, when the cover's sentence names nobody: the front page's ten largest are not all of them, the annexure is ---- */
{const cov=pg(`360 57:DETAILS OF THE OFFER FOR SALE BY THE TOP 2 SELLING SHAREHOLDERS
345 24:NAME OF SELLING SHAREHOLDER | 192:TYPE | 254:NUMBER OF SHARES OFFERED | 443:WEIGHTED AVERAGE COST
325 68:Asha Sample | 164:Promoter | 220:Selling Up to 3,000,000 Equity Shares of face value | 502:0.28
313 164:Shareholder | 254:of ₹ 5 each aggregating up to ₹ [●] million
300 68:Ravi Sample HUF | 164:Promoter | 222:Group Up to 1,000,000 Equity Shares of face value | 502:1.27
288 164:Selling Shareholder | 254:₹ 5 each aggregating up to ₹ [●] million
270 25:For a complete list of the Selling Shareholders, see “Annexure A” on page 4.
200 25:INITIAL PUBLIC OFFER OF UP TO 6,000,500 EQUITY SHARES THROUGH AN OFFER FOR SALE BY THE SELLING SHAREHOLDERS`);
 const an=pg(`530 296:ANNEXURES TO THIS RED HERRING PROSPECTUS
510 387:ANNEXURE A
490 36:The details of the Selling Shareholders and the maximum number of Equity Shares offered by each of them are set forth below:
470 44:Sr. | 72:Name of the Selling Shareholders | 217:Number of Equity Shares offered | 569:Date of consent
450 39:Promoter Selling Shareholders
438 43:1. | 66:Asha Sample | 211:Up to 3,000,000 Equity Shares of face value of ₹5 each May 12, 2026 | 566:August 10, 2026 | 787:0.28
426 211:aggregating to ₹ [●] million
414 39:Promoter Group Selling Shareholders
402 43:2. | 66:Ravi Sample HUF | 211:Up to 1,000,000 Equity Shares of face value of ₹5 each May 12, 2026 | 566:August 10, 2026 | 787:1.27
390 211:aggregating to ₹ [●] million
378 39:Investor Selling Shareholders
366 43:3. | 66:Garnet Investments (Mauritius) Pte Up to 2,000,000 Equity Shares of face value of ₹5 each | 566:May 21, 2026 | 787:62.38`),bn=pg(`530 44:Sr. | 72:Name of the Selling Shareholders | 217:Number of Equity Shares offered | 569:Date of consent
510 66:Ltd | 211:aggregating to ₹ [●] million
498 43:4. | 66:Mahesh Opal | 211:Up to 500 Equity Shares of face value of ₹5 each | 566:May 13, 2026 | 778:18.85
486 211:aggregating to ₹ [●] million
474 39:Total | 211:Up to 6,000,500 Equity Shares`);
 const G=[cov,[],[],[],an,bn],f={cover:{ofs:{sh:6000500,cr:null}}},T=sellerTable(G,tx(G),f);is("sellers from the annexure",T&&[T.page,T.list.map(x=>[x.name,x.sh,x.kind])],[5,[["Asha Sample",3000000,"P"],["Ravi Sample HUF",1000000,"PG"],["Garnet Investments (Mauritius) Pte Ltd",2000000,"X"],["Mahesh Opal",500,"X"]]]);
 is("a list that doesn't add up names nobody",sellerTable([cov],tx([cov]),f),null);
 const mid=pg(`431 220:DETAILS OF THE OFFER FOR SALE
420 51:NAMES OF THE | 197:NUMBER OF EQUITY SHARES | 338:WEIGHTED AVERAGE COST
399 48:SHAREHOLDERS | 152:TYPE | 241:MILLION)
389 147:Promoter | 195:Up to [●] Equity Shares of face value
378 39:Mehul Sample | 151:Selling | 195:of ₹1 each aggregating up to ₹18,300 | 437:0.08
368 142:Shareholder | 195:million
357 149:Investor | 195:Up to [●] Equity Shares of face value
352 49:Frontier Garnet
347 151:Selling | 195:of ₹1 each aggregating up to ₹10,000 | 433:199.31
342 52:Holdings Pte. Ltd.
336 142:Shareholder | 195:million
326 40:As certified by Sample & Co., Chartered Accountants.`),M=sellerTable([mid],tx([mid]),{cover:{ofs:{sh:null,cr:2830}}});is("names beside the middle of their lines",M&&M.list.map(x=>[x.name,x.cr,x.cost,x.kind]),[["Mehul Sample",1830,0.08,"P"],["Frontier Garnet Holdings Pte. Ltd.",1000,199.31,"X"]])}
is("a KPI's unit, one word for each",[kpiShow({name:"Net Debt to Equity",unit:"Ratio",vals:{FY25:"1.41x",FY26:"-1.44x"}},["FY25","FY26"]),kpiShow({name:"Net Working Capital Days",unit:"Days",vals:{FY25:"27",FY26:"48"}},["FY25","FY26"])].map(k=>[k.n,k.u,...k.c]),[["Net Debt to Equity","times","1.41","−1.44"],["Net Working Capital Days","days","27","48"]]);
is("customers counted in millions are no rupees",[["Total Customer Base",true],["Revenue per customer",false],["Capital employed per user",false]].map(([n])=>KCOUNT.test(n)&&!KMONEY.test(n)),[true,false,false]);
/* ---- 1 January 2027: fourteen RHPs read again. An offer for sale given in shares was printed as "Nil" or "0%" of the issue ---- */
{const c=t=>coverOffer([t]),a=c("INITIAL PUBLIC OFFERING OF UP TO [●] EQUITY SHARES OF FACE VALUE OF ₹1 EACH OF SAMPLE LIMITED AGGREGATING UP TO ₹[●] MILLION COMPRISING A FRESH ISSUE OF UP TO [●] EQUITY SHARES OF FACE VALUE OF ₹1 EACH AGGREGATING UP TO ₹6,000.00 MILLION (THE “FRESH ISSUE”) AND AN OFFER FOR SALE (THE “OFFER FOR SALE”) OF UP TO 1,000,266 EQUITY SHARES OF FACE VALUE OF ₹1 EACH AGGREGATING UP TO ₹[●] MILLION BY GARNET HOLDINGS PTE. LTD. ( THE “PROMOTER SELLING SHAREHOLDER”). THE FACE VALUE OF EQUITY SHARES IS ₹1 EACH."),
 b=c("INITIAL PUBLIC OFFERING OF UP TO [●] EQUITY SHARES OF FACE VALUE ₹1 EACH AGGREGATING UP TO ₹[●] MILLION COMPRISING A FRESH ISSUE OF UP TO [●] EQUITY SHARES OF FACE VALUE ₹1 EACH AGGREGATING UP TO ₹2,000.00 MILLION (“FRESH ISSUE”) AND AN OFFER FOR SALE OF UP TO 8,000,000 EQUITY SHARES OF FACE VALUE OF ₹1 EACH AGGREGATING UP TO ₹[●] MILLION AND UPTO 1,000,236 EQUITY SHARES OF FACE VALUE OF ₹1 EACH AGGREGATING UP TO ₹[●] MILLION, BY THE PROMOTER SELLING SHAREHOLDERS AND INVESTOR SELLING SHAREHOLDERS, RESPECTIVELY (AS DEFINED HEREINAFTER) (THE “OFFER FOR SALE”). THE FACE VALUE OF THE EQUITY SHARES IS ₹1 EACH.");
 is("an offer for sale behind its own bracket",a&&a.ofs&&a.ofs.sh,1000266);is("two parts of an offer for sale together",b&&b.ofs&&b.ofs.sh,9000236);
 is("a total only when both parts are in rupees",[[{fresh:{v:750},ofsShares:{v:3e7},hasOFS:true},{fresh:750,ofs:null}],[{fresh:{v:750},ofsShares:{v:3e7},hasOFS:true},{fresh:750,ofs:300}],[{fresh:{v:750},hasOFS:false},{fresh:750,ofs:0}]].map(([f,o])=>offerOpen(f,o)),[true,false,false]);
 is("no share of half an issue",splitText({hasOFS:true,ofsShares:{v:3e7},split:{qib:{pct:50,how:"not more than"},nii:{pct:15,how:"not less than"},retail:{pct:35,how:"not less than"}}},{offer:{fresh:750,ofs:null}}).includes("₹"),false)}
/* ---- little tables headed by their product, a table of the peers' own below them, a unit in every column ---- */
{const K0=(T,T2)=>{const G=[pg(T),...(T2?[pg(T2)]:[])];W.peers=[];W.years=[];return extractKPIs(G,tx(G),{basis:{start:1,end:G.length}},{name:{v:"Sample Rubber Limited"}},[{name:"Opal Tyre Limited"}])};
 const H=`Particulars | 250:Fiscal 2026 | 330:Fiscal 2025 | 410:Fiscal 2024`,K=K0(`760 72:Operational KPIs
745 72:Tyre Flap
730 200:(Figures in Million unit)
715 72:${H}
700 72:Capacity | 260:43.20 | 340:43.20 | 420:43.20
685 72:Production | 260:34.05 | 340:30.32 | 420:33.02
640 72:Tyre Tube
625 200:(Figures in Million unit)
610 72:${H}
595 72:Capacity | 260:27.61 | 340:25.00 | 420:25.00
580 72:Production | 260:23.06 | 340:23.59 | 420:20.72
540 72:Operational KPI of Peers
525 72:Opal Tyre Limited
510 72:${H}
495 72:Capacity | 260:1.51 | 340:1.40 | 420:0.15
480 72:Production | 260:0.68 | 340:0.61 | 420:0.05`);
 is("capacity of each product, none of a peer's",K&&K.rows.map(r=>[r.name,r.unit,r.vals.FY26]),[["Tyre Flap: Capacity","million units","43.20"],["Tyre Flap: Production","million units","34.05"],["Tyre Tube: Capacity","million units","27.61"],["Tyre Tube: Production","million units","23.06"]]);
 const M=kpiGrid([pg(`700 72:Manufacturing Capacity | 260:9160 MTPA | 340:8160 MTPA | 420:8616 MTPA`)],1,1);is("tonnes are no rupees",M[0][0].cells.map(c=>c.s),["Manufacturing Capacity (MTPA)","9160","8160","8616"])}
/* ---- risk factor without its s, a company's own past is not its business ---- */
is("a heading in the singular",HEADS.risk[1].test("SECTION II - RISK FACTOR\nAn investment in Equity Shares"),true);
{const A=aboutFromDoc([`OUR BUSINESS\nOverview\nOur company was incorporated in the year 2004 as “Sample Rubber Private Limited” pursuant to Certificate of Incorporation issued by the Registrar of Companies.\nThe company got converted into a public company and its name was changed by a special resolution passed in the general meeting of our shareholders.\nWe are engaged in the business of manufacturing of tyres, tubes and rubber compound for the makers of commercial vehicles.\nOur tubes are sold in eleven states of India through a network of ninety dealers and our own four depots.`],{business:{start:1,end:1}},false);is("the business, not the certificate",/^We are engaged/.test(A),true)}
/* ---- lists of strengths and plans ---- */
{const Q=qualFactors([`BASIS FOR OFFER PRICE\nQualitative Factors\n1. A Proven, Acquisition-Led Expansion Strategy Driving Scale and Diversification\n2. Comprehensive Laboratory Solutions Platform With End-To-End Value Chain Capabilities, Long-Standing Supplier\nPartnerships, And A Broad Portfolio\n3. Largest contract manufacturer in the large and fast-growing hygiene manufacturing industry in Fiscal\n2025, per the Sample Report\n4. Experienced leadership team in transformer manufacturing-Led by an experienced Promoter\nQuantitative Factors`],{basis:{start:1,end:1}});
 is("strengths whole",Q&&Q.list,["A Proven, Acquisition-Led Expansion Strategy Driving Scale and Diversification","Comprehensive Laboratory Solutions Platform With End-To-End Value Chain Capabilities, Long-Standing Supplier Partnerships, And A Broad Portfolio","Largest contract manufacturer in the large and fast-growing hygiene manufacturing industry in Fiscal 2025, per the Sample Report","Experienced leadership team in transformer manufacturing"]);
 const L=[];let y=760;const put=(x,t,d)=>{y-=d;L.push(y+" "+x+":"+t)};put(72,"Our Strategies",0);["Strategic expansion into value-added processing and complementary manufacturing","Expanding our presence across domestic and international markets","Pursue strategic acquisitions and inorganic growth"].forEach((h,i)=>{y-=24;L.push(y+" 72:• | 100:"+h);if(!i)put(100,"capabilities",12);put(100,"We intend to strengthen our presence in complementary segments of the sample industry by",24);put(100,"progressively expanding our participation in processing and manufacturing activities, while",12);put(100,"continuing to use our existing operations and the relationships we have built over years.",12)});
 const S=stratHeads([pg(L.join("\n"))],{business:{start:1,end:1}});is("plans behind a bullet set apart",S&&S.list.map(h=>h.t),["Strategic expansion into value-added processing and complementary manufacturing capabilities","Expanding our presence across domestic and international markets","Pursue strategic acquisitions and inorganic growth"])}
/* ---- a name and "[●] Equity Shares" in one cell ---- */
{const an=pg(`510 36:ANNEXURE A – DETAILS OF THE SELLING SHAREHOLDERS
450 39:Promoter Selling Shareholders
438 39:1. | 62:Asha Sample | 264:[●] Equity Shares aggregating up to ₹1,500.00 million | 563:0.01
426 39:TOTAL (A) | 264:[●] Equity Shares aggregating up to ₹1,500.00 million
414 39:Other Selling Shareholders
402 39:2. | 62:Opal Partners | 264:[●] Equity Shares aggregating up to ₹600.00 million | 563:5.71
390 39:3. | 62:GARNET India Opportunities Scheme 1 [●] Equity Shares aggregating up to ₹5,300.00 million | 563:10.87
378 39:TOTAL (B) | 264:[●] Equity Shares aggregating up to ₹5,900.00 million`),T=sellerTable([[],[],[],[],an],tx([[],[],[],[],an]),{cover:{ofs:{sh:null,cr:740}}});is("every seller of the annexure",T&&T.list.map(x=>[x.name,x.cr]),[["Asha Sample",150],["Opal Partners",60],["GARNET India Opportunities Scheme 1",530]])}
}finally{[W.peers,W.years,D,W.kpis,W.company]=keep}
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
                want = [[[1.2, 3.1], 4, None], [[None, None], None, 1], [[None, None], None, None], [[1.2, 3.1], 1, None], [[None, None], None, 1], [[1.2, 3.1], 1, None]]
                print(f"stake      {'OK' if stake == want else f'{stake}, should be {want}'}", flush=True)
                failed += stake != want
                wrong = json.loads(pg.evaluate("s=>window.__ev(s)", PRICES))
                print(f"prices     {'not tried: the first document has no closing price' if wrong is None else 'OK' if not wrong else f'the second sum fails at {wrong}'}", flush=True)
                failed += bool(wrong)
                wrong = json.loads(pg.evaluate("s=>window.__ev(s)", TABLES))
                print(f"tables     {'OK' if not wrong else '; '.join(wrong)}", flush=True)
                failed += bool(wrong)
                wrong = json.loads(pg.evaluate("s=>window.__ev(s)", SHAPES))
                print(f"shapes     {'OK' if not wrong else '; '.join(wrong)}", flush=True)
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
