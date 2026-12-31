#!/usr/bin/env python3
"""
The tabs on a laptop and on a phone, two documents opened one right after the other, and the pages of the report.

    python3 tests/check_page.py FOLDER_WITH_RHP_PDFS

Needs Playwright and two of the RHPs named in tests/facts.json (lalbaba.pdf and supreet.pdf); see check_facts.py. Run it before publishing any
change to index.html: every line must say OK.
"""
import json, os, sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from check_facts import served  # noqa: E402
from check_saved import Page, bad, ok  # noqa: E402

GROUPS = {"rep": ["report", "lt", "score", "studio"], "doc": ["overview", "flags", "risks", "cap", "sections"], "num": ["workbench", "comp", "bench"],
          "live": ["pulse", "anchor"], "track": ["track"]}
SEEN = r"""(()=>{const vis=e=>!!(e&&e.offsetParent),on=q=>[...document.querySelectorAll(q)].filter(b=>b.getAttribute("aria-selected")==="true").map(b=>b.dataset.tab||b.dataset.grp);
return JSON.stringify({main:on(".tmain button"),page:on(".tabs [data-tab]"),open:[...document.querySelectorAll(".tabpanel")].filter(p=>!p.hidden).map(p=>p.id.slice(4)),
row:[...document.querySelectorAll(".tg")].filter(vis).flatMap(g=>[...g.querySelectorAll("button")].map(b=>b.dataset.tab)),pdf:[...document.querySelectorAll('#btnPdf,[data-act="pdf"]')].filter(vis).length})})()"""
BOX = r"""(()=>JSON.stringify({b:[...document.querySelectorAll(".tmain button")].map(b=>{const r=b.getBoundingClientRect(),i=document.createRange();i.selectNodeContents(b.firstChild);const t=i.getBoundingClientRect();return [r.top,r.width,t.left-r.left,r.right-t.right].map(Math.round)}),
wide:document.documentElement.scrollWidth-innerWidth}))()"""


def tabs(p):
    see = lambda: json.loads(p.pg.evaluate(SEEN))  # noqa: E731
    s = see()
    ok("the page opens on the report", s["main"] == ["rep"] and s["open"] == ["report"] and s["row"] == GROUPS["rep"], s)
    p.load("supreet")
    wrong = []
    for g, names in GROUPS.items():
        for n in names:
            p.ev(f"openTab('{n}')")
            p.pg.wait_for_timeout(60)
            s = see()
            # a main tab with one page shows no second row
            if s["main"] != [g] or s["page"] != [n] or s["open"] != [n] or s["row"] != (names if len(names) > 1 else []) or n == "report" and s["pdf"] != 1:
                wrong.append([n, s])
    ok("each of the 15 pages opens under its main tab, and the report has one Download button", not wrong, wrong[:2])
    p.ev("openTab('risks')")
    p.pg.locator('.tmain [data-grp="num"]').click()
    p.pg.locator('.tmain [data-grp="doc"]').click()
    s = see()
    ok("a main tab comes back to the page last open in it", s["open"] == ["risks"], s)
    p.pg.locator('.tmain [data-grp="doc"]').press("ArrowRight")
    s = see()
    ok("the arrow keys move along the tabs", s["main"] == ["num"], s)
    for w in (1366, 1040, 768, 390, 360, 320):
        p.pg.set_viewport_size({"width": w, "height": 800})
        p.pg.wait_for_timeout(250)
        b = json.loads(p.pg.evaluate(BOX))
        one = len({x[0] for x in b["b"]}) == 1 and all(x[2] >= 0 and x[3] >= 0 for x in b["b"])
        ok(f"at {w} pixels the five main tabs stand in one line", one and (w < 761 or max(x[1] for x in b["b"]) - min(x[1] for x in b["b"]) <= 1) and b["wide"] <= 0, b)


def two(p):
    """The peers of the first document are still loading when the second one opens: nothing of the first may end up in the second."""
    held, hold = [], [True]
    p.pg.route("**/data/fund/**", lambda r: held.append(r) if hold[0] else r.continue_())
    p.reader()
    p.pg.set_input_files("#file", os.path.join(p.pdfs, "lalbaba.pdf"))
    p.pg.wait_for_function("window.__ev('W.company').startsWith('Lal')&&window.__ev('D&&!!D.uses')", timeout=300000)
    for _ in range(100):
        if held:
            break
        p.pg.wait_for_timeout(200)
    first = json.loads(p.ev("JSON.stringify(W.peers.map(x=>x.name))"))
    p.pg.set_input_files("#file", os.path.join(p.pdfs, "supreet.pdf"))
    p.pg.wait_for_function("window.__ev('W.company').startsWith('Supreet')&&window.__ev('D&&!!D.uses')", timeout=300000)
    want = json.loads(p.ev("JSON.stringify(W.peers.map(x=>x.name))"))
    n, hold[0] = len(held), False
    for r in held:
        r.continue_()
    p.pg.wait_for_function("window.__ev('SV.done')", timeout=120000)
    p.pg.wait_for_timeout(2500)
    got = json.loads(p.ev("JSON.stringify([W.peers.map(x=>x.name),(W.results||[]).map(x=>x.name)])"))
    ok("the second document has its own peers and no others", n > 0 and first and not set(first) & set(want) and got[0] == want and all(x in want for x in got[1]), [n, first, want, got])
    got = json.loads(p.ev(EARLY))
    ok("a PDF asked for before the peers and prices are in waits for them", got == [["Loading prices and peers…", True, False], ["Download", False, True]], got)


# the download button pressed while the site's data is still on its way (another document opened meanwhile ends the wait)
EARLY = r"""(async()=>{const keep=[window.html2canvas,window.jspdf,SV.done,D],b=document.createElement("button"),rest=t=>new Promise(k=>setTimeout(k,t));b.textContent="Download";window.html2canvas=()=>{};window.jspdf={jsPDF:function(){}};SV.done=false;let ended=false;
downloadPdf(b).then(()=>{ended=true});await rest(500);const a=[b.textContent,b.disabled,ended];D={};await rest(400);const z=[b.textContent,b.disabled,ended];[window.html2canvas,window.jspdf,SV.done,D]=keep;return JSON.stringify([a,z])})()"""


# made-up sections: a short one, one of a page and a half, one a few lines too long, a long table, a block taller than a page
PAGES = r"""(()=>{const foot='<div class="r-foot"><span>a</span><span>b</span><span>1 / 9</span></div>',sec=(n,h)=>`<div class="rp"><div class="r-top"><span class="r-mini"><b>Sample</b></span><span>IPO Note</span></div><div class="r-h"><span class="r-num">0${n}</span><div><span class="r-kick">k</span><h2>Point ${n}</h2></div></div>${h}${foot}</div><div class="html2pdf__page-break"></div>`;
const tb=(n,k)=>`<table class="t2"><thead><tr><th>Item</th><th>FY26</th></tr></thead><tbody>${Array.from({length:n},(_,i)=>`<tr><td>${k}${i+1}</td><td>${i}</td></tr>`).join("")}</tbody></table>`,h3=t=>`<h3 class="mh">${t}</h3>`,note=t=>`<p class="small2">${t}</p>`,li=n=>Array.from({length:n},(_,i)=>`<li>Risk ${i+1}: ${"words of a risk that runs over the line ".repeat(3)}</li>`).join("");
const root=document.createElement("div");root.className="report r2wrap";root.style.cssText="position:absolute;left:0;top:0;width:794px";document.body.appendChild(root);
root.innerHTML='<div class="rep2">'+[sec(2,note("One line.")),sec(3,h3("A")+tb(14,"a")+note("n1")+h3("B")+tb(8,"b")+note("n2")+h3("C")+tb(9,"c")+note("n3")),sec(4,h3("W")+tb(21,"w")+h3("R")+`<ol class="rk2" data-min="5">${li(8)}</ol>`),sec(5,h3("L")+tb(70,"l")+note("end")),sec(6,'<div class="box2" style="height:1500px">tall</div>'),sec(7,note("Notes."))].join("")+"</div>";
const n=paginateReport(root),out=[...root.querySelectorAll(".rep2>.rp")].map(p=>{const K=[...p.children].filter(c=>!c.matches(".r-top,.r-h,.r-foot,.wm,style")),b=Math.max(0,...K.map(c=>c.offsetTop+c.offsetHeight)),f=p.querySelector(".r-foot").offsetTop,rows=[...p.querySelectorAll("tbody td:first-child")].map(c=>c.textContent);return {no:[...p.querySelectorAll(".r-num")].map(x=>x.textContent).join("+"),b,f,h:K.filter(c=>c.matches("h3")).map(c=>c.textContent).join(""),last:K[K.length-1].tagName,rows,th:p.querySelectorAll("thead").length,li:p.querySelectorAll("li").length,no2:p.querySelector(".r-foot span:last-child").textContent}});
root.remove();return JSON.stringify({n,out})})()"""


def pages(p):
    r = json.loads(p.ev(PAGES))
    P, by = r["out"], {}
    for x in P:
        by.setdefault(x["no"], []).append(x)
    ok("every numbered point starts on a page of its own", sorted(by) == ["02", "03", "04", "05", "06", "07"] and len(by["02"]) == 1, [x["no"] for x in P])
    ok("space stays above the foot of every page, and no page ends with a heading", all(x["b"] <= x["f"] - 24 and x["last"] != "H3" for x in P), [[x["no"], x["b"], x["f"], x["last"]] for x in P])
    a = by["03"]
    ok("a point of a page and a half is shared out evenly, its tables whole and its headings with them",
       len(a) == 2 and [x["h"] for x in a] in (["A", "BC"], ["AB", "C"]) and [q for x in a for q in x["rows"]] == [f"{k}{i}" for k, n in (("a", 14), ("b", 8), ("c", 9)) for i in range(1, n + 1)], [[x["h"], x["b"]] for x in a])
    ok("a few lines too many: at most three risks go, never below five, and the point stays on one page", len(by["04"]) == 1 and 5 <= by["04"][0]["li"] <= 8, [[x["b"], x["li"]] for x in by["04"]])
    a = by["05"]
    ok("a long table goes on under its heading row, and no row is lost", len(a) >= 2 and all(x["th"] == 1 for x in a) and [q for x in a for q in x["rows"]] == [f"l{i}" for i in range(1, 71)], [[x["th"], len(x["rows"]), x["b"]] for x in a])
    ok("a block taller than a page is printed smaller", len(by["06"]) == 1, [x["b"] for x in by["06"]])
    ok("the pages are numbered", [x["no2"] for x in P] == [f"{i + 1} / {r['n']}" for i in range(r["n"])], [x["no2"] for x in P])


def main():
    from playwright.sync_api import sync_playwright
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    pdfs = sys.argv[1]
    with served(pdfs) as url, sync_playwright() as pw:
        b = pw.chromium.launch()
        for f in (tabs, two, pages):
            p = Page(b.new_context(viewport={"width": 1366, "height": 800}), url, pdfs)
            f(p)
            ok(f"no error on the page ({f.__name__})", not p.errs, p.errs[:3])
        b.close()
    print("all OK" if not bad else f"{len(bad)} wrong")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
