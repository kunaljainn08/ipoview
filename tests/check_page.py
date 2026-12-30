#!/usr/bin/env python3
"""
The tabs on a laptop and on a phone, and two documents opened one right after the other.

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


def main():
    from playwright.sync_api import sync_playwright
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    pdfs = sys.argv[1]
    with served(pdfs) as url, sync_playwright() as pw:
        b = pw.chromium.launch()
        for f in (tabs, two):
            p = Page(b.new_context(viewport={"width": 1366, "height": 800}), url, pdfs)
            f(p)
            ok(f"no error on the page ({f.__name__})", not p.errs, p.errs[:3])
        b.close()
    print("all OK" if not bad else f"{len(bad)} wrong")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
