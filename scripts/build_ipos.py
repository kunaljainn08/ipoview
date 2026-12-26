#!/usr/bin/env python3
"""
IPOView's IPO record (runs on GitHub Actions after the benchmark job; standard library only).

  data/ipos.json  every IPO listed on NSE since April 2025, main board and SME: issue price, the first day's open and close,
                  the return 1, 3, 6 and 12 months on, later splits and bonus issues, industry and P/E at the issue price.
  data/qtr.json   the latest quarterly (SMEs: half-yearly) results each of those companies has filed with NSE.

Everything comes from NSE's own files and pages: its list of past issues, daily price files (whose "previous close" on the
first day is the issue price), corporate actions and results filings. Nothing is estimated; what isn't there stays blank.
"""
import datetime as dt, io, json, os, re, statistics, sys, time, urllib.parse, zipfile
import xml.etree.ElementTree as ET

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch_peer_data import Client, read_csv, parse_date, filed_at, file_day, _local, DATA, IST  # noqa: E402

NSE = "https://www.nseindia.com/"
ARC = "https://nsearchives.nseindia.com/"
START = "2025-04-01"
SHARES = ("EQ", "BE", "BZ", "SM", "ST", "SZ")
COLS = ["sym", "name", "board", "listed", "issue", "open", "close", "adj", "ind", "pe", "ipe", "isin", "m1", "m3", "m6", "y1", "sh", "last"]
SPANS = (("m1", 30), ("m3", 91), ("m6", 182), ("y1", 365))
QCOLS = ["end", "m", "rev", "ebitda", "pbt", "pbe", "pat", "filed", "revP", "patP", "url", "oi"]
KEEP_Q = 6      # results kept per company: enough to hold the same quarter of the year before


def log(m):
    print(m, flush=True)


def load(name, default):
    try:
        with open(os.path.join(DATA, name), encoding="utf-8") as f:
            return json.load(f)
    except Exception:  # noqa: BLE001
        return default


def save(name, obj):
    with open(os.path.join(DATA, name), "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, separators=(",", ":"))


def fnum(s):
    try:
        return float(str(s).replace(",", "").strip())
    except (TypeError, ValueError):
        return None


def day(s):
    """A date from NSE's pages ("24-DEC-2026", "2026-12-24"), or None."""
    return parse_date(str(s or "").strip().title())


def session(cli):
    """NSE's pages answer only with the cookies its site hands out, even when the page that sets them refuses to open."""
    for page in ("", "market-data/new-stock-exchange-listings-today"):
        try:
            cli.get(NSE + page, referer=NSE, accept="text/html", tries=1)
            break
        except Exception:  # noqa: BLE001
            pass


def nraw(cli, path):
    for k in range(3):
        try:
            return json.loads(cli.get(NSE + path, referer=NSE, accept="application/json", tries=1).decode("utf-8", "replace"))
        except Exception:  # noqa: BLE001 - the cookies run out now and then: ask for new ones
            if k == 2:
                raise
            time.sleep(1 + 2 * k)
            session(cli)


def nget(cli, path):
    j = nraw(cli, path)
    return j if isinstance(j, list) else (j.get("data") or [])


# ---------------------------------------------------------------- daily price files
class Days:
    """NSE's daily price files, each read once per run. A holiday has none."""

    def __init__(self, cli, upto):
        self.cli, self.upto, self.got = cli, upto, {}

    def get(self, d):
        if d > self.upto or d.weekday() > 5:
            return None
        if d not in self.got:
            rows = None
            try:
                b = self.cli.get(f"{ARC}content/cm/BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip", referer=NSE, tries=1)
                z = zipfile.ZipFile(io.BytesIO(b))
                raw = read_csv(z.read(next(n for n in z.namelist() if n.lower().endswith(".csv"))).decode("utf-8", "replace"))
                if file_day(raw, d) == d:
                    rows = {}
                    for r in raw:
                        if r.get("SctySrs") in SHARES and r.get("TckrSymb"):
                            rows[r["TckrSymb"]] = {"o": fnum(r.get("OpnPric")), "c": fnum(r.get("ClsPric")), "pc": fnum(r.get("PrvsClsgPric")),
                                                   "isin": r.get("ISIN", ""), "s": r["SctySrs"], "n": r.get("FinInstrmNm", "")}
            except Exception:  # noqa: BLE001 - a holiday, or not published yet
                rows = None
            self.got[d] = rows
            time.sleep(0.2)
        return self.got[d]

    def before(self, d, back=8):
        """The last trading day before `d`: (day, rows), or (None, None)."""
        for k in range(1, back + 1):
            r = self.get(d - dt.timedelta(k))
            if r:
                return d - dt.timedelta(k), r
        return None, None


# ---------------------------------------------------------------- new listings
def nkey(name):
    """A company's name reduced to what two spellings share: "Leap India Limited" and "LEAP INDIA LIMITED"."""
    t = re.sub(r"\([^)]*\)|&|\band\b", " ", str(name or "").lower())
    w = [x for x in re.sub(r"[^a-z0-9 ]", " ", t).split() if x not in ("limited", "ltd", "the", "pvt", "private", "company", "co")]
    return " ".join(w)


def same_name(a, b):
    a, b = nkey(a), nkey(b)
    if not a or not b:
        return False
    if a == b or a.replace(" ", "") == b.replace(" ", ""):
        return True
    # the price file cuts long names and shortens words: the first two words must agree
    x, y = a.split(), b.split()
    return len(x) > 1 and len(y) > 1 and x[0] == y[0] and len(x[0]) > 2 and (x[1].startswith(y[1][:4]) or y[1].startswith(x[1][:4]))


def tidy_name(n):
    n = re.sub(r"\s+", " ", re.sub(r"\s*-\s*(?:For Profit|Special Withdrawal).*$", "", str(n or ""), flags=re.I)).strip(" .")
    if n.isupper():
        n = " ".join(w if len(w) <= 3 and w not in ("LTD", "AND", "THE", "OF") else w.capitalize() for w in n.split())
    return re.sub(r"\bL(?:td\.?|TD\.?|IMITED)$", "Limited", n)


def past_issues(cli, since):
    """NSE's list of past public issues, equity only, bidding ended on or after `since`. A listing long after the bidding is a
    move from the SME board, a rights issue or a debenture of an older company, not an IPO."""
    out = []
    try:
        rows = nget(cli, "api/public-past-issues")
    except Exception as e:  # noqa: BLE001
        log(f"NSE's list of past issues: not available ({type(e).__name__})")
        return out
    for r in rows:
        end, ld = day(r.get("ipoEndDate")), day(r.get("listingDate"))
        if r.get("securityType") not in ("Equity", "SME") or not r.get("symbol") or not end or end < since:
            continue
        if ld and not 0 <= (ld - end).days <= 25:
            continue
        b = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", str(r.get("priceRange") or "").replace(",", ""))]
        out.append({"sym": r["symbol"].strip(), "name": tidy_name(r.get("company") or r.get("companyName")), "sme": r["securityType"] == "SME",
                    "end": end, "listed": ld, "px": fnum(r.get("issuePrice")), "lo": b[0] if b else None, "hi": b[-1] if b else None})
    out.sort(key=lambda x: (x["listed"] is None, x["end"]))
    return out


def live_closed(since):
    """Issues the live job saw closing (data/ipo-live.json): NSE's list of past issues misses a few."""
    out = []
    for i in load("ipo-live.json", {}).get("issues") or []:
        end = day(i.get("close"))
        if i.get("status") == "closed" and end and end >= since:
            b = i.get("band") or {}
            out.append({"sym": i["sym"], "name": tidy_name(i.get("name")), "sme": str(i.get("series") or "").upper() == "SME", "end": end,
                        "listed": None, "px": None, "lo": b.get("lo"), "hi": b.get("hi")})
    return out


def first_day(days, c):
    """The first day the share is in NSE's price file. Returns (day, symbol, line) or None while it hasn't listed."""
    d0 = c["listed"] or c["end"] + dt.timedelta(1)
    for k in range(26):
        d = d0 + dt.timedelta(k)
        if d > days.upto:
            return None
        rows = days.get(d)
        if not rows:
            continue
        sym = c["sym"] if c["sym"] in rows else next((s for s, r in rows.items() if same_name(r["n"], c["name"]) and r["pc"]
                                                     and (c["lo"] or 0) - 0.01 <= r["pc"] <= (c["hi"] or 1e9) + 0.01), None)
        if not sym:
            continue
        _, old = days.before(d)
        # already trading the day before: a follow-on offer by a listed company
        if not old or sym in old or any(r["isin"] and r["isin"] == rows[sym]["isin"] for r in old.values()):
            return None
        return d, sym, rows[sym]
    return None


def new_listings(cli, days, rows, since):
    have = {r["sym"] for r in rows}
    n = 0
    for c in past_issues(cli, since) + live_closed(since):
        if c["sym"] in have or any(same_name(r["name"], c["name"]) and abs((day(r["listed"]) - c["end"]).days) < 40 for r in rows):
            continue
        hit = first_day(days, c)
        if not hit:
            continue
        d, sym, x = hit
        if d.isoformat() < START:
            continue
        px = c["px"] if c["px"] else x["pc"]
        if not px or not x["o"] or not x["c"] or sym in have:
            continue
        if x["pc"] and abs(px / x["pc"] - 1) > 0.011:
            log(f"{sym}: issue price {px} on NSE's list, but {x['pc']} is the base price of its first day; left out until they agree")
            continue
        rows.append(dict.fromkeys(COLS) | {"sym": sym, "name": c["name"], "board": "SME" if x["s"] in ("SM", "ST", "SZ") else "Main",
                                           "listed": d.isoformat(), "issue": px, "open": x["o"], "close": x["c"], "adj": 1, "isin": x["isin"]})
        have.add(sym)
        n += 1
        log(f"New listing: {sym} ({c['name']}), {d}, issue {px}, first day {x['o']} to {x['c']}")
    return n


# ---------------------------------------------------------------- splits, bonus issues, rights
def factor(subject, prev=None, fv=None):
    """How many of today's shares one share became ("Bonus 1:1" gives 2; "From Rs 10/- To Rs 2/-" gives 5). A rights issue
    gives the price adjustment, from the close before it (`prev`). 1 when the action leaves the count alone."""
    s, k = re.sub(r"\s+", " ", str(subject or "")), 1.0
    m = re.search(r"(?:split|sub-?\s?division|consolidation)[^0-9]*?(?:From)?\s*(?:Rs?e?s?\.?|₹)?\s*(\d+(?:\.\d+)?)\s*/?-?.{0,40}?To\s*(?:Rs?e?s?\.?|₹)?\s*(\d+(?:\.\d+)?)", s, re.I)
    if m and float(m.group(2)) > 0:
        k *= float(m.group(1)) / float(m.group(2))
    m = re.search(r"bonus[^0-9]{0,30}(\d+)\s*:\s*(\d+)", s, re.I)
    if m and int(m.group(2)):
        k *= (int(m.group(1)) + int(m.group(2))) / int(m.group(2))
    m = re.search(r"rights?[^0-9]{0,30}(\d+)\s*:\s*(\d+)(?:.{0,30}?premium[^0-9]{0,12}(\d+(?:\.\d+)?))?", s, re.I)
    if m and prev and int(m.group(1)) and int(m.group(2)) and (m.group(3) or fv):
        a, b, px = int(m.group(1)), int(m.group(2)), float(m.group(3) or 0) + (fv or 0)
        if px < prev:
            k *= prev / ((b * prev + a * px) / (a + b))
    return k


def corporate_actions(cli, days, rows, ca, frm, to):
    """Splits, bonus and rights issues with an ex-date in the period, for companies in the list. Returns False if NSE refused."""
    by, ok, n = {r["sym"]: r for r in rows}, True, 0
    for idx in ("equities", "sme"):
        a = frm
        while a <= to:
            b = min(to, a + dt.timedelta(89))
            try:
                got = nget(cli, f"api/corporates-corporateActions?index={idx}&from_date={a:%d-%m-%Y}&to_date={b:%d-%m-%Y}")
            except Exception as e:  # noqa: BLE001
                log(f"Corporate actions {idx} {a} to {b}: not available ({type(e).__name__})")
                ok, got = False, []
            for x in got:
                r, ex = by.get(x.get("symbol")), day(x.get("exDate"))
                if not r or not ex or ex > to or ex.isoformat() <= r["listed"]:
                    continue
                sub = str(x.get("subject") or "")
                if not re.search(r"bonus|split|sub-?\s?division|consolidation|right", sub, re.I):
                    continue
                prev = None
                if re.search(r"right", sub, re.I):
                    _, p = days.before(ex)
                    prev = ((p or {}).get(r["sym"]) or {}).get("c")
                k = round(factor(sub, prev, fnum(x.get("faceVal"))), 4)
                # a bonus and a split can share one day, each on a line of its own; the same action listed twice counts once
                what = "".join(c for c, w in (("B", r"bonus"), ("S", r"split|division|consolidation"), ("R", r"right")) if re.search(w, sub, re.I))
                if abs(k - 1) < 0.0005 or any(e[2] == what and abs((day(e[0]) - ex).days) <= 3 for e in ca.get(r["sym"], [])):
                    continue
                L = ca.setdefault(r["sym"], [])
                L.append([ex.isoformat(), k, what])
                L.sort()
                n += 1
                log(f"{r['sym']}: {sub.strip()} on {ex}: earlier prices divided by {k:g}")
            a = b + dt.timedelta(1)
            time.sleep(0.5)
    return ok


def fac(ca, sym, d):
    """The share count factor in force on a day (ISO date)."""
    k = 1.0
    for ex, f, _ in ca.get(sym, []):
        if ex <= d:
            k *= f
    return k


# ---------------------------------------------------------------- the list itself
def returns(days, rows, ca, budget):
    """The return 1, 3, 6 and 12 months after listing, on the issue price: the close on that day, or the last one before it."""
    t0, todo = time.time(), {}
    for r in rows:
        for k, n in SPANS:
            d = day(r["listed"]) + dt.timedelta(n)
            if r.get(k) is None and d <= days.upto and (days.upto - d).days <= 60:
                todo.setdefault(d, []).append((r, k))
    done = 0
    for d in sorted(todo):
        if time.time() - t0 > budget:
            break
        for back in range(11):
            p = d - dt.timedelta(back)
            x = days.get(p)
            if not x:
                continue
            left = []
            for r, k in todo[d]:
                q = x.get(r["sym"])
                if q and q["c"] and p.isoformat() >= r["listed"]:
                    r[k] = round((q["c"] * fac(ca, r["sym"], p.isoformat()) / r["issue"] - 1) * 100, 2)
                    done += 1
                else:
                    left.append((r, k))
            todo[d] = left
            if not left:
                break
    return done


def enrich(rows, ca, bench, prices):
    """Industry, share count, P/E at the issue price and the last close of shares that didn't trade today."""
    C = {c: i for i, c in enumerate(bench.get("cols") or [])}
    B = {b[0]: b for b in bench.get("rows") or []}
    lv = bench.get("lv") or []
    P = prices.get("prices") or {}
    isin = {v.get("isin"): s for s, v in P.items() if v.get("isin")}
    g = lambda s, k: B[s][C[k]] if s in B and k in C else None  # noqa: E731

    def median_pe(sym, ind, sme):
        """Median P/E of the industry's other companies, today: the same board first, then both, then the wider group."""
        def pes(level, board):
            out = []
            for s, b in B.items():
                i = b[C["ind"]]
                if s == sym or i is None or not 0 <= i < len(lv) or lv[i][level] != lv[ind][level] or (board is not None and (b[C["board"]] > 0) != board):
                    continue
                pat, mc, fl = b[C["pat"]], b[C["mcap"]], b[C["flags"]] or 0
                if pat and pat > 0 and mc and not fl & (2 | 16 | 64 | 128) and (b[C["rev"]] or 0) >= 5:
                    out.append(mc / pat)
            return out
        for level, board in ((3, sme), (3, None), (2, sme), (2, None), (1, sme), (1, None)):
            a = pes(level, board)
            if len(a) >= 8:
                return round(statistics.median(a), 1)
        return None

    for r in rows:
        s = r["sym"]
        if s not in P and r.get("isin") in isin:      # the company changed its symbol
            log(f"{s} now trades as {isin[r['isin']]}")
            if s in ca:
                ca[isin[r["isin"]]] = ca.pop(s)
            s = r["sym"] = isin[r["isin"]]
        r["adj"] = round(fac(ca, s, prices.get("date") or "9999"), 4)
        r["last"] = None
        if s not in P and g(s, "price"):
            r["last"] = round(g(s, "price") * fac(ca, s, g(s, "pdate") or prices.get("date") or "9999"), 2)
        i = g(s, "ind")
        if i is not None and 0 <= i < len(lv):
            r["indName"], r["_i"] = lv[i][3], i
        if r.get("sh") is None and g(s, "shares"):
            r["sh"] = round(g(s, "shares") / r["adj"], 4)
        # the year before the issue: filed as such, or as last year's column of the first full-year results after listing
        if r.get("pe") is None and r.get("sh") and g(s, "fy"):
            ly = day(r["listed"])
            fy, m = ly.year + (ly.month > 3), re.match(r"FY(\d\d)$", g(s, "fy") or "")
            pat = None if not m else g(s, "pat") if int(m.group(1)) == (fy - 1) % 100 else g(s, "patP") if int(m.group(1)) == fy % 100 else None
            if pat and pat > 0 and not (g(s, "flags") or 0) & 16:
                r["pe"] = round(r["issue"] * r["sh"] / pat, 1)
        if r.get("pe") is not None and r.get("ipe") is None and r.get("_i") is not None:
            r["ipe"] = median_pe(s, r["_i"], r["board"] == "SME")
        r.pop("_i", None)


# ---------------------------------------------------------------- results since listing
def parse_period(blob, end):
    """The reporting period's own figures (a quarter; six months for SMEs) from a results filing, in ₹ crore."""
    root = ET.fromstring(blob)
    ctx = {}
    for c in root.iter():
        if _local(c.tag) != "context":
            continue
        d = {"id": c.get("id"), "s": None, "e": None, "dim": False}
        for e in c.iter():
            n = _local(e.tag)
            if n == "startDate":
                d["s"] = parse_date(e.text)
            elif n == "endDate":
                d["e"] = parse_date(e.text)
            elif n in ("explicitMember", "typedMember"):
                d["dim"] = True
        ctx[d["id"]] = d
    facts = {}
    for el in list(root):
        c = ctx.get(el.get("contextRef"))
        if c:
            facts.setdefault(_local(el.tag), []).append((c, (el.text or "").strip()))
    # the shortest stretch that ends on the filing's date and carries a profit line
    names = ("ProfitBeforeTax", "ProfitLossForPeriod", "ProfitLossForThePeriod", "ProfitLossFromOrdinaryActivitiesBeforeTax", "ProfitLossBeforeTax")
    per = {c["id"]: c for n in names for c, v in facts.get(n, []) if c["s"] and c["e"] == end and not c["dim"] and v}
    if not per:
        raise ValueError("no figures for the period")
    c = min(per.values(), key=lambda x: ((x["e"] - x["s"]).days, x["id"]))

    def num(*ns):
        for n in ns:
            for k, v in facts.get(n, []):
                if k["id"] == c["id"] and fnum(v) is not None:
                    return fnum(v)
        return None

    def excise():
        v = num("ExciseDuty", "ExciseDutyOnSales", "ExciseDutyOnSaleOfGoods")
        if v is not None:
            return v
        ids = {k["id"] for k, t in facts.get("DescriptionOfOtherExpenses", []) if re.search("excise", t, re.I) and (k["s"], k["e"]) == (c["s"], c["e"])}
        vals = [fnum(v) for k, v in facts.get("OtherExpenses", []) if k["id"] in ids and fnum(v) is not None]
        return sum(vals) if vals else None

    rev = num("RevenueFromOperations")
    bank = rev is None and num("InterestEarned") is not None
    if bank:
        rev = num("Income", "InterestEarned")
    if rev is None:      # insurers: insurance revenue, or premiums net of reinsurance
        rev = num("InsuranceRevenue", "NetPremiumIncome")
    ed = excise()
    if rev and ed and 0 < ed < rev:
        rev -= ed
    pbt = num("ProfitBeforeTax", "ProfitLossFromOrdinaryActivitiesBeforeTax", "ProfitLossBeforeTax")
    pbe = num("ProfitBeforeExceptionalItemsAndTax", "ProfitBeforeExceptionalAndExtraordinaryItemsAndTax", "ProfitBeforeExtraordinaryItemsAndTax",
              "ProfitLossBeforeExceptionalItemsAndTax")
    pat = num("ProfitLossForPeriod", "ProfitLossForPeriodBeforeMinorityInterest", "ProfitLossForThePeriod",
              "ProfitLossAfterTaxesMinorityInterestAndShareOfProfitLossOfAssociates", "ProfitLossAfterTaxAndExtraordinaryItems",
              "ProfitLossAfterTaxBeforeExtraordinaryItems")
    fin, dep, oi = num("FinanceCosts"), num("DepreciationDepletionAndAmortisationExpense", "DepreciationAndAmortisationExpense"), num("OtherIncome")
    # EBITDA is without other income, which is kept beside it: some RHPs count it in, and the two have to be compared alike
    ebitda = None if bank or pbe is None or fin is None or dep is None or rev is None else pbe + fin + dep - (oi or 0)
    cr = lambda v: None if v is None else round(v / 1e7, 2)  # noqa: E731
    return {"m": round((c["e"] - c["s"]).days / 30.4), "rev": cr(rev), "ebitda": cr(ebitda), "pbt": cr(pbt), "pbe": cr(pbe), "pat": cr(pat), "oi": cr(oi)}


def pick_periods(entries):
    """The newest filing of each period, consolidated when the company files it for its latest period."""
    out = {}
    for e in entries:
        x, end = str(e.get("xbrl") or ""), day(e.get("qe_Date"))
        if not x.lower().endswith(".xml") or not end or "financial" not in str(e.get("type") or "financial").lower():
            continue
        c = str(e.get("consolidated") or "").lower()
        b = "C" if "consol" in c and "non" not in c else "S"
        w = filed_at(e.get("broadcast_Date") or e.get("creation_Date"))
        if (b, end) not in out or w > out[(b, end)]["when"]:
            out[(b, end)] = {"when": w, "xbrl": x, "url": e.get("ixbrl") or x, "end": end}
    if not out:
        return "S", []
    new = max(k[1] for k in out)
    b = "C" if ("C", new) in out else "S"
    return b, sorted((v for k, v in out.items() if k[0] == b), key=lambda v: v["end"], reverse=True)


TYPE = urllib.parse.quote("Integrated Filing- Financials")


def filings_of(cli, sym, sme):
    for idx in (("sme", "equities") if sme else ("equities", "sme")):
        rows = nget(cli, f"api/integrated-filing-results?index={idx}&symbol={urllib.parse.quote(sym)}&period_ended=all&type={TYPE}")
        time.sleep(0.4)
        if rows:
            return rows
    return []


def filed_since(cli, frm, to):
    """Symbols that filed results between two dates (every company on NSE), or None if NSE refused."""
    out = set()
    for idx in ("equities", "sme"):
        for page in range(1, 9):
            try:
                j = nraw(cli, f"api/integrated-filing-results?index={idx}&from_date={frm:%d-%m-%Y}&to_date={to:%d-%m-%Y}&size=1000&page={page}&type={TYPE}")
            except Exception as e:  # noqa: BLE001
                log(f"Results filed {frm} to {to} ({idx}): not available ({type(e).__name__})")
                return None
            rows = j if isinstance(j, list) else j.get("data") or []
            out |= {r.get("symbol") for r in rows}
            time.sleep(0.4)
            if len(rows) < 1000:
                break
    return out


def results(cli, rows, bench, budget, today):
    """Bring data/qtr.json up to date: companies that filed since the last run, and those never looked at."""
    st = load("qtr.json", {})
    co, C = st.setdefault("co", {}), {c: i for i, c in enumerate(bench.get("cols") or [])}
    annual = {b[0]: b[C["rev"]] for b in bench.get("rows") or []} if C else {}
    # the last full year on file, for a first result that has no filing of a year ago to stand beside
    year = {b[0]: [b[C["fy"]], b[C["rev"]], b[C["ebitda"]], b[C["patT"]] if b[C["patT"]] is not None else b[C["pat"]]]
            for b in bench.get("rows") or [] if re.match(r"FY\d\d$", b[C["fy"]] or "") and not (b[C["flags"]] or 0) & (2 | 16)} if C else {}
    by = {r["sym"]: r for r in rows}
    for s in [s for s in co if s not in by]:
        co.pop(s)
    since = day(st.get("to")) or today
    filed = filed_since(cli, since - dt.timedelta(3), today)
    stale = (today - dt.timedelta(35)).isoformat()
    todo = [s for s in by if s not in co] + [s for s in co if filed and s in filed] + [s for s in co if co[s].get("ck", "") < stale and not (filed and s in filed)]
    t0, n, new, run = time.time(), 0, 0, 0
    for s in todo:
        if time.time() - t0 > budget or run >= 8:
            break
        try:
            b, per = pick_periods(filings_of(cli, s, by[s]["board"] == "SME"))
            run = 0
        except Exception as e:  # noqa: BLE001
            run += 1
            log(f"{s}: results list not available ({type(e).__name__})")
            continue
        old = {q[0]: dict(zip(QCOLS, q)) for q in (co.get(s) or {}).get("q", []) if (co.get(s) or {}).get("b") == b}
        out = []
        for p in per[:KEEP_Q]:
            e, when = p["end"].isoformat(), p["when"].date().isoformat()
            q = old.get(e)
            if not q or q["filed"] != when or "oi" not in q:
                try:
                    x = parse_period(cli.get(p["xbrl"], referer=NSE, tries=2), p["end"])
                    if "NBFC" in p["xbrl"].upper():      # interest is a lender's main cost: EBITDA says nothing about it
                        x["ebitda"] = None
                    a = annual.get(s)
                    # a filing typed in the wrong unit: a quarter can't be fifty times the year, or a five-hundredth of it
                    if a and a > 5 and x["rev"] and not 0.002 < abs(x["rev"]) * 12 / max(x["m"], 1) / a < 50:
                        raise ValueError(f"revenue {x['rev']} against {a} a year")
                    q = {"end": e, "filed": when, **x}
                    new += 1
                except Exception as ex:  # noqa: BLE001
                    log(f"{s}: results for {e} not read ({type(ex).__name__}: {str(ex)[:60]})")
                    continue
                time.sleep(0.3)
            q["url"] = p["url"]
            out.append(q)
        for i, q in enumerate(out):
            ly = next((z for z in out if z["end"][5:7] == q["end"][5:7] and int(z["end"][:4]) == int(q["end"][:4]) - 1 and z["m"] == q["m"]), None)
            q["revP"], q["patP"] = (ly["rev"], ly["pat"]) if ly else (None, None)
            if i:
                q["url"] = None
        co[s] = {"b": b, "ck": today.isoformat(), "q": [[q.get(c) for c in QCOLS] for q in out]}
        if per and not out:      # filed, but in a layout this job can't read
            co[s]["x"] = 1
        n += 1
    for s, v in co.items():
        v.pop("fy", None)
        if s in year and year[s][1] is not None:
            v["fy"] = year[s]
    if filed is not None:
        st["to"] = today.isoformat()
    left = sum(1 for s in by if s not in co)
    out = {"to": st.get("to"), "source": "Results filed with NSE (XBRL), the figures of the period itself. Amounts in ₹ crore.", "cols": QCOLS,
           "co": {s: co[s] for s in sorted(co)}}
    save("qtr.json", out)
    log(f"Results since listing: {n} companies read, {new} filings; {sum(1 for v in co.values() if v['q'])} have results, {left} still to do")
    return left


def main():
    cli = Client()
    session(cli)
    st = load("ipos.json", {"cols": COLS, "rows": [], "inds": []})
    prices, bench = load("prices.json", {}), load("bench.json", {})
    upto = day(prices.get("date"))
    if not upto:
        log("No price file yet; nothing to do")
        return
    inds, cols = st.get("inds") or [], st.get("cols") or COLS
    rows = []
    for a in st.get("rows") or []:
        r = dict.fromkeys(COLS) | dict(zip(cols, a))
        r["indName"] = inds[r["ind"]] if r.get("ind") is not None and 0 <= r["ind"] < len(inds) else None
        rows.append(r)
    ca = st.get("ca") or {}
    days = Days(cli, upto)
    since = max(dt.date.fromisoformat(START) - dt.timedelta(12), dt.date.fromisoformat(os.environ["IPOS_SINCE"]) if os.environ.get("IPOS_SINCE")
                else upto - dt.timedelta(75))
    n = new_listings(cli, days, rows, since)
    frm = (day(st.get("caTo")) or dt.date.fromisoformat(START)) - dt.timedelta(4)
    ca_ok = corporate_actions(cli, days, rows, ca, frm, upto)
    enrich(rows, ca, bench, prices)
    filled = returns(days, rows, ca, float(os.environ.get("IPOS_BUDGET", "420")))
    rows.sort(key=lambda r: (r["listed"], r["sym"]), reverse=True)
    names, ix = [], {}
    for r in rows:
        k = r.pop("indName", None)
        if k and k not in ix:
            ix[k] = len(names)
            names.append(k)
        r["ind"] = ix.get(k)
    save("ipos.json", {"updated": upto.isoformat(), "caTo": upto.isoformat() if ca_ok else st.get("caTo") or START,
                       "source": "NSE: list of past issues, daily price files, corporate actions and company pages. P/E at issue uses the EPS in each RHP, or the profit of that year filed after listing.",
                       "cols": COLS, "inds": names, "ca": ca, "rows": [[r.get(c) for c in COLS] for r in rows]})
    log(f"IPO record: {len(rows)} companies ({n} new), {filled} returns filled in, {len(ca)} with a split, bonus or rights issue")
    results(cli, rows, bench, float(os.environ.get("QTR_BUDGET", "600")), dt.datetime.now(IST).date())


if __name__ == "__main__":
    main()
