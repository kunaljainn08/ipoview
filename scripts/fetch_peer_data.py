#!/usr/bin/env python3
"""
IPOView peer data fetcher (runs on GitHub Actions; standard library only).

1. Prices: downloads the latest official end-of-day price file ("bhavcopy")
   from NSE, falling back to BSE, and writes data/prices.json.
2. Company figures: for NSE-listed companies, finds the latest two year-end
   results filed with NSE (the filings for periods ending in March, which carry
   the full financial year), reads the figures from the XBRL as the exchange
   published them, and writes one small file per company to data/fund/.
   data/fund/index.json lists every company with its name and industry.
   Companies are checked in turns, within a time budget per run, so the whole
   market is covered over a day of runs and then kept up to date.

Nothing is estimated: figures are read exactly as filed. If a download fails,
the previous figures are kept and the failure is logged.
"""
import csv, datetime as dt, gzip, html, http.cookiejar, io, json, os, re, sys, time, urllib.parse, urllib.request, zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA = os.path.join(ROOT, "data")
FUND = os.path.join(DATA, "fund")
import xml.etree.ElementTree as ET
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
LOG = []


def log(msg):
    print(msg, flush=True)
    LOG.append(msg)


class Client:
    """Small HTTP client that keeps cookies (NSE needs a session cookie)."""

    def __init__(self):
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))

    def get(self, url, referer=None, accept="*/*", tries=3, timeout=40):
        last = None
        for i in range(tries):
            req = urllib.request.Request(url, headers={
                "User-Agent": UA, "Accept": accept, "Accept-Language": "en-US,en;q=0.9",
                "Accept-Encoding": "gzip", "Connection": "keep-alive",
                **({"Referer": referer} if referer else {})})
            try:
                with self.op.open(req, timeout=timeout) as r:
                    body = r.read()
                    if r.headers.get("Content-Encoding") == "gzip":
                        body = gzip.decompress(body)
                    return body
            except Exception as e:  # noqa: BLE001 - log and retry
                last = e
                time.sleep(2 + 3 * i)
        raise last


def weekdays_back(n=10):
    d = dt.datetime.now(IST).date()
    out = []
    while len(out) < n:
        if d.weekday() < 5:
            out.append(d)
        d -= dt.timedelta(days=1)
    return out


def read_csv(text):
    rows = list(csv.DictReader(io.StringIO(text)))
    return [{(k or "").strip(): (v or "").strip() for k, v in r.items()} for r in rows]


def first_csv_in_zip(blob):
    with zipfile.ZipFile(io.BytesIO(blob)) as z:
        name = next(n for n in z.namelist() if n.lower().endswith(".csv"))
        return z.read(name).decode("utf-8", "replace")


# ---------------------------------------------------------------- prices
def file_day(rows, d):
    """The trading day written inside a price file. On a holiday the exchange can serve the previous day's prices under the
    holiday's address (NSE did on 25 Dec 2026), so the address is never taken for the date."""
    for r in rows[:20]:
        for k in ("TradDt", "BizDt", "DATE1", "Index Date"):
            t = parse_date(r.get(k))
            if t:
                return t
    return d


def fetch_bse_manual(cli, manual):
    """Closing prices for the BSE-only companies in data/manual.json, from the latest BSE bhavcopy (matched by ISIN or scrip code)."""
    want = {}
    for sym, m in manual.items():
        p = m.get("price") or {}
        if p.get("isin") or p.get("bse"):
            want[sym] = (p.get("isin", ""), str(p.get("bse", "")))
    if not want:
        return {}
    for d in weekdays_back(6):
        ymd = d.strftime("%Y%m%d")
        url = f"https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{ymd}_F_0000.CSV"
        try:
            rows = read_csv(cli.get(url, referer="https://www.bseindia.com/").decode("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001
            log(f"BSE bhavcopy {ymd} (hand-added companies): not available ({type(e).__name__})")
            continue
        out = {}
        for r in rows:
            for sym, (isin, code) in want.items():
                if (isin and r.get("ISIN") == isin) or (code and str(r.get("FinInstrmId", "")) == code):
                    try:
                        out[sym] = {"c": float(r["ClsPric"]), "d": file_day(rows, d).isoformat()}
                    except (KeyError, ValueError):
                        pass
        if out:
            log(f"BSE bhavcopy {ymd}: prices for {len(out)} hand-added companies")
            return out
    return {}


def fetch_prices(cli, since=None):
    """Latest NSE bhavcopy (UDiFF format), else BSE, newer than `since`. Returns dict or None."""
    for d in weekdays_back(8):
        if since and d <= since:
            break
        ymd = d.strftime("%Y%m%d")
        url = f"https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip"
        out, day = {}, d
        try:
            rows = read_csv(first_csv_in_zip(cli.get(url, referer="https://www.nseindia.com/")))
            day = file_day(rows, d)
            for r in rows:
                if r.get("SctySrs") not in ("EQ", "BE", "BZ", "SM", "ST"):
                    continue
                try:
                    out[r["TckrSymb"]] = {"c": float(r["ClsPric"]), "isin": r.get("ISIN", ""), "n": r.get("FinInstrmNm", ""), "s": r.get("SctySrs", "")}
                except (KeyError, ValueError):
                    continue
        except Exception as e:  # noqa: BLE001
            log(f"NSE bhavcopy {ymd}: not available ({type(e).__name__})")
        if not out:
            # the security-wise bhavcopy (sec_bhavdata_full) is published separately; it has no ISIN or name, so keep those from the last file
            url2 = f"https://nsearchives.nseindia.com/products/content/sec_bhavdata_full_{d.strftime('%d%m%Y')}.csv"
            try:
                prev = {}
                try:
                    with open(os.path.join(DATA, "prices.json"), encoding="utf-8") as f:
                        prev = json.load(f).get("prices", {})
                except Exception:  # noqa: BLE001
                    pass
                rows = read_csv(cli.get(url2, referer="https://www.nseindia.com/").decode("utf-8", "replace"))
                day = file_day(rows, d)
                for r in rows:
                    if r.get("SERIES") not in ("EQ", "BE", "BZ", "SM", "ST"):
                        continue
                    try:
                        o = prev.get(r["SYMBOL"], {})
                        out[r["SYMBOL"]] = {"c": float(r["CLOSE_PRICE"]), "isin": o.get("isin", ""), "n": o.get("n", ""), "s": r.get("SERIES", "")}
                    except (KeyError, ValueError):
                        continue
                if out:
                    url = url2
            except Exception as e:  # noqa: BLE001
                log(f"NSE security-wise bhavcopy {ymd}: not available ({type(e).__name__})")
        if not out:
            continue
        if since and day <= since:
            log(f"NSE bhavcopy {ymd}: a holiday, the file repeats the prices of {day}")
            continue
        log(f"NSE bhavcopy {ymd}: {len(out)} prices of {day}")
        return {"exchange": "NSE", "date": day.isoformat(), "source": url, "prices": out}
    for d in weekdays_back(8):
        if since and d <= since:
            break
        ymd = d.strftime("%Y%m%d")
        url = f"https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{ymd}_F_0000.CSV"
        try:
            rows = read_csv(cli.get(url, referer="https://www.bseindia.com/").decode("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001
            log(f"BSE bhavcopy {ymd}: not available ({type(e).__name__})")
            continue
        out = {}
        for r in rows:
            try:
                key = r.get("TckrSymb") or r.get("FinInstrmId")
                out[key] = {"c": float(r["ClsPric"]), "isin": r.get("ISIN", ""), "n": r.get("FinInstrmNm", ""), "code": r.get("FinInstrmId", "")}
            except (KeyError, ValueError):
                continue
        day = file_day(rows, d)
        if out and not (since and day <= since):
            log(f"BSE bhavcopy {ymd}: {len(out)} prices of {day}")
            return {"exchange": "BSE", "date": day.isoformat(), "source": url, "prices": out}
    return None


# ---------------------------------------------------------------- results
def nse_session(cli):
    cli.get("https://www.nseindia.com/", accept="text/html", tries=1)


def parse_date(s):
    for f in ("%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d", "%d %b %Y", "%d-%B-%Y"):
        try:
            return dt.datetime.strptime((s or "").strip()[:11], f).date()
        except ValueError:
            pass
    return None


def filed_at(s):
    for f in ("%d-%b-%Y %H:%M:%S", "%d-%b-%Y %H:%M", "%d-%b-%Y"):
        try:
            return dt.datetime.strptime((s or "").strip(), f)
        except ValueError:
            pass
    return dt.datetime.min


def pick_annual(entries, keep=2, month=3):
    """From NSE results listings, keep the latest filings for periods ending in March (the financial year end),
    per basis (consolidated / standalone), newest first. A fourth-quarter filing is preferred to the annual one for
    the same year: it carries both this year's and last year's full-year figures."""
    groups = {}
    for e in entries:
        xbrl = next((v for k, v in e.items() if isinstance(v, str) and "xbrl" in k.lower() and v.lower().endswith(".xml")), None)
        if not xbrl:
            continue
        to = parse_date(e.get("toDate") or e.get("to_date") or e.get("qe_Date") or "")
        if not to or to.month != month:
            continue
        cons = str(e.get("consolidated") or "").lower()
        basis = "Standalone" if ("non" in cons or "standalone" in cons) else ("Consolidated" if "consol" in cons else "Standalone")
        rel = str(e.get("relatingTo") or e.get("period") or "")
        q4 = 1 if re.search(r"fourth|q4", rel, re.I) else 0
        integ = 1 if "integrated" in str(e.get("type") or "").lower() else 0
        if integ:
            q4 = 1  # integrated filings for a March quarter carry the full year (FourD)
        filed = e.get("creation_Date") or e.get("broadcast_Date") or e.get("filingDate") or e.get("broadCastDate") or ""
        when = filed_at(filed)
        cand = {"to": to, "filed": filed, "when": when, "xbrl": xbrl, "basis": basis, "audited": e.get("audited", ""),
                "period": rel or ("Integrated filing" if integ else ""), "q4": q4, "integ": integ,
                "revision": str(e.get("type_Sub") or "").lower().startswith("revis")}
        key = (basis, to)
        cur = groups.get(key)
        # newer format first, then the fourth-quarter filing, then the latest (a revision replaces the original)
        if not cur or (integ, q4, when) > (cur["integ"], cur["q4"], cur["when"]):
            groups[key] = cand
    out = []
    for basis in ("Consolidated", "Standalone"):
        rows = sorted((g for (b, _), g in groups.items() if b == basis), key=lambda g: g["to"], reverse=True)
        out += rows[:keep]
    return out



# ---------------------------------------------------------------- reading XBRL
def _local(tag):
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag.split(":")[-1]


def parse_xbrl(blob, half=False):
    """Full-year figures from an NSE results XBRL (old results format or integrated filing).
    Amounts in crore (EPS and face value in rupees). Returns dict or raises ValueError."""
    root = ET.fromstring(blob)
    ctx = {}
    for c in root.iter():
        if _local(c.tag) != "context":
            continue
        cid = c.get("id")
        d = {"id": cid, "s": None, "e": None, "inst": False, "dim": False}
        for e in c.iter():
            n = _local(e.tag)
            if n == "startDate":
                d["s"] = (e.text or "").strip()
            elif n == "endDate":
                d["e"] = (e.text or "").strip()
            elif n == "instant":
                d["e"] = (e.text or "").strip(); d["inst"] = True
            elif n in ("explicitMember", "typedMember"):
                d["dim"] = True
        ctx[cid] = d
    facts = {}
    for el in list(root):
        cr = el.get("contextRef")
        if not cr:
            continue
        facts.setdefault(_local(el.tag), []).append({"c": ctx.get(cr, {}), "v": (el.text or "").strip()})

    def txt(n):
        return next((f["v"] for f in facts.get(n, []) if f["v"]), None)

    def days(c):
        try:
            return (dt.date.fromisoformat(c["e"]) - dt.date.fromisoformat(c["s"])).days
        except Exception:  # noqa: BLE001
            return None

    # banks file in the banking format: revenue is total income (interest earned + other income)
    bank = not any(not f["c"].get("dim") for f in facts.get("RevenueFromOperations", [])) and any(
        not f["c"].get("dim") for f in facts.get("InterestEarned", []))
    rev_name = "Income" if bank and any(not f["c"].get("dim") for f in facts.get("Income", [])) else ("InterestEarned" if bank else "RevenueFromOperations")
    rev_f = [f for f in facts.get(rev_name, []) if not f["c"].get("dim")]
    by_id = {f["c"].get("id"): f["c"] for f in rev_f}
    cy = py = None
    fd = by_id.get("FourD")
    def rv(c):
        f = next((f for f in rev_f if f["c"].get("id") == c.get("id")), None)
        try:
            return float(f["v"]) if f else None
        except ValueError:
            return None
    od = by_id.get("OneD")
    # older NSE files give the full year (FourD) the quarter's dates; accept that only when FourD is clearly larger
    # than the quarter, because for a company whose year ends in December, a March FourD really is one quarter
    short_ok = bool(fd and fd.get("e") and fd["e"][5:7] == "03" and (days(fd) or 0) < 350 and rv(fd) is not None
                    and (od is None or rv(od) is None or abs(rv(fd)) > 1.5 * abs(rv(od))))
    if fd and fd.get("e") and ((days(fd) or 0) >= 350 or short_ok):
        cy, py = fd, by_id.get("FiveD")
    else:
        yr = sorted([f["c"] for f in rev_f if (days(f["c"]) or 0) >= 350], key=lambda c: c["e"], reverse=True)
        if yr:
            cy = yr[0]
            py = next((c for c in yr if c["e"] < cy["e"]), None)
    if not cy and half:
        # a company listed during the year has only quarterly filings on NSE: take the longest year-to-date period
        # (six months or more), marked as part of a year so the page uses only its margins and balance sheet
        yr = sorted([f["c"] for f in rev_f if (days(f["c"]) or 0) >= 150], key=lambda c: ((days(c) or 0), c["e"]), reverse=True)
        if yr:
            cy = yr[0]
    if not cy:
        raise ValueError("no full-year figures")

    def isnum(v):
        try:
            float(v); return True
        except ValueError:
            return False

    def num(names, c, inst=False):
        for n in names:
            fs = [f for f in facts.get(n, []) if not f["c"].get("dim") and f["v"] != "" and isnum(f["v"])]
            if inst:
                f = next((f for f in fs if f["c"].get("inst") and f["c"].get("e") == c["e"]), None) or next((f for f in fs if f["c"].get("id") == c["id"]), None)
            else:
                f = next((f for f in fs if f["c"].get("id") == c["id"]), None) or next(
                    (f for f in fs if not f["c"].get("inst") and f["c"].get("s") == c["s"] and f["c"].get("e") == c["e"]
                     and not re.fullmatch(r"(?:One|Two|Three)D", f["c"].get("id") or "")), None)
            if f:
                return float(f["v"])
        return None

    cr = lambda v: None if v is None else round(v / 1e7, 4)  # noqa: E731
    x = {"rev": cr(num([rev_name], cy)), "revP": cr(num([rev_name], py)) if py else None,
         "oi": cr(num(["OtherIncome"], cy)), "fin": cr(num(["FinanceCosts"], cy)),
         "dep": cr(num(["DepreciationDepletionAndAmortisationExpense", "DepreciationAndAmortisationExpense"], cy)),
         "pbe": cr(num(["ProfitBeforeExceptionalItemsAndTax", "ProfitBeforeExceptionalAndExtraordinaryItemsAndTax"], cy)), "pbt": cr(num(["ProfitBeforeTax"], cy)),
         "pat": cr(num(["ProfitLossForPeriod", "ProfitLossForThePeriod", "ProfitLossForPeriodFromContinuingOperations"], cy)),
         "mat": cr(num(["CostOfMaterialsConsumed"], cy)), "pur": cr(num(["PurchasesOfStockInTrade"], cy)),
         "inv": cr(num(["ChangesInInventoriesOfFinishedGoodsWorkInProgressAndStockInTrade"], cy)),
         "eps": num(["DilutedEarningsLossPerShareFromContinuingAndDiscontinuedOperations", "DilutedEarningsLossPerShareFromContinuingOperations", "DilutedEarningsPerShare"], cy),
         "cap": cr(num(["PaidUpValueOfEquityShareCapital"], cy)), "fv": num(["FaceValueOfEquityShareCapital"], cy)}
    # profit and equity that belong to the company's own shareholders (after minority interest). SMEs file in the older
    # (non Ind AS) format, where "ProfitLossForThePeriod" is already after minority interest
    nonind = bool(facts.get("ProfitBeforeExceptionalAndExtraordinaryItemsAndTax") or facts.get("ShareholdersFunds"))
    if nonind:
        x["pat"] = cr(num(["ProfitLossForPeriodBeforeMinorityInterest", "ProfitLossForThePeriod"], cy))
    po = num(["ProfitLossForThePeriod"] if nonind else ["ProfitOrLossAttributableToOwnersOfParent"], cy)
    x["pato"] = cr(po) if po else None  # some filers leave it at 0: then the total profit is used
    x["cfo"] = cr(num(["CashFlowsFromUsedInOperatingActivities"], cy))
    x["capex"] = cr(num(["PurchaseOfPropertyPlantAndEquipmentClassifiedAsInvestingActivities"], cy))
    # excise duty: alcobev (and similar) companies file it as an "other expenses" line described as excise duty, on the
    # DetailsOfOtherExpensesAxis. Revenue from operations includes it, so the page compares these companies net of excise
    def excise(c):
        if not c:
            return None
        v = num(["ExciseDuty", "ExciseDutyOnSales", "ExciseDutyOnSaleOfGoods"], c)
        if v is not None:
            return v
        ids = {f["c"].get("id") for f in facts.get("DescriptionOfOtherExpenses", [])
               if re.search(r"excise", f["v"] or "", re.I) and f["c"].get("s") == c.get("s") and f["c"].get("e") == c.get("e")}
        vals = [float(f["v"]) for f in facts.get("OtherExpenses", []) if f["c"].get("id") in ids and f["v"] != "" and isnum(f["v"])]
        return sum(vals) if vals else None
    x["ed"] = cr(excise(cy))
    x["edP"] = cr(excise(py)) if py else None
    if bank:
        x["pbe"] = cr(num(["ProfitBeforeExtraordinaryItemsAndTax", "ProfitLossFromOrdinaryActivitiesBeforeTax"], cy))
        x["pbt"] = cr(num(["ProfitLossFromOrdinaryActivitiesBeforeTax", "ProfitBeforeExtraordinaryItemsAndTax"], cy))
        x["pat"] = cr(num(["ProfitLossAfterTaxesMinorityInterestAndShareOfProfitLossOfAssociates", "ProfitLossForThePeriod", "ProfitLossForPeriod"], cy))
        x["eps"] = num(["DilutedEarningsPerShareAfterExtraordinaryItems", "DilutedEarningsPerShareBeforeExtraordinaryItems"], cy)
        x["fin"] = x["dep"] = x["oi"] = None  # interest is a bank's cost of goods: EBITDA, ROCE and debt/equity don't apply
    x["te"] = cr(num(["Equity", "EquityAttributableToOwnersOfParent", "TotalEquity", "ShareholdersFunds"], cy, True))
    x["teo"] = cr(num(["EquityAttributableToOwnersOfParent", "ShareholdersFunds"], cy, True)) or None
    x["scap"] = cr(num(["EquityShareCapital", "ShareCapital"], cy, True))
    if bank and x["te"] is None:
        c0, r0 = num(["Capital"], cy, True), num(["ReservesAndSurplus"], cy, True)
        if c0 is not None and r0 is not None:
            x["te"] = cr(c0 + r0)
    bn = num(["BorrowingsNoncurrent", "NoncurrentBorrowings", "LongTermBorrowings"], cy, True)
    bc = num(["BorrowingsCurrent", "CurrentBorrowings", "ShortTermBorrowings"], cy, True)
    x["borr"] = cr((bn or 0) + (bc or 0)) if (bn is not None or bc is not None) else None
    if bank:
        x["borr"] = None
        x["bank"] = True
    x["cash"] = cr(num(["CashAndCashEquivalents"], cy, True))
    x["cb"] = cr(num(["BankBalanceOtherThanCashAndCashEquivalents"], cy, True))
    # paid-up capital typed in the wrong unit (seen in SME filings): the balance sheet's share capital is used instead
    if x["cap"] and x["scap"] and not 0.2 < x["cap"] / x["scap"] < 5:
        x["cap"] = x["scap"]
    warn = []
    if x["te"] is None:
        oe = num(["OtherEquity"], cy, True)
        if oe is None:
            oe = num(["OtherEquity"], cy)
        if oe is not None and x["cap"] is not None:
            x["te"] = round(x["cap"] + oe / 1e7, 4)
    if bank:
        warn.append("Bank: revenue is total income (interest earned plus other income); EBITDA, ROCE and debt/equity don't apply.")
    # face value left blank, or something else typed there (seen in SME filings: the number of shares)
    std_fv = (1, 2, 5, 10, 20, 50, 100)
    if x["fv"] not in std_fv and x["cap"] and x["eps"]:
        po = num(["ProfitOrLossAttributableToOwnersOfParent"], cy)
        if po is None and x["pat"] is not None:
            po = x["pat"] * 1e7
        if po:
            sh = po / x["eps"]
            f0 = x["cap"] * 1e7 / sh if sh else 0
            fv = next((v for v in (1, 2, 5, 10, 100) if abs(f0 / v - 1) < 0.03), None)
            if fv and sh > 0:
                warn.append(f"The filing gives face value as {x['fv'] if x['fv'] is not None else 'blank'}; ₹{fv} is worked out from profit ÷ EPS.")
                x["fv"] = fv
    if x["fv"] is not None and not 0.5 <= x["fv"] <= 1000:
        x["fv"] = None
    nat = txt("NatureOfReportStandaloneConsolidated") or txt("WhetherResultsAreStandaloneOrConsolidated") or ""
    return {"name": txt("NameOfTheCompany") or txt("NameOfCompany"), "symbol": txt("Symbol"),
            "basis": "Consolidated" if re.search("consol", nat, re.I) else "Standalone",
            "fy": ("CY" if cy["e"][5:7] == "12" else "FY") + cy["e"][2:4], "periodEnd": cy["e"], "x": x, "warn": warn,
            "months": round((days(cy) or 365) / 30.4)}


# ---------------------------------------------------------------- companies
XV = 3


def fsafe(sym):
    return re.sub(r"[^A-Za-z0-9]", "_", sym)


def listings(cli, sym, month=3, mk=None):
    """Year-end filings with XBRL: the integrated listing (2025 onwards) first; the older results listing
    only when the integrated one doesn't already give two year-ends. Main-board companies are listed under
    index=equities and NSE Emerge (SME) companies under index=sme; the one that answered is returned so the
    next run asks it first."""
    q = urllib.parse.quote(sym)
    order = [mk] + [x for x in ("equities", "sme") if x != mk] if mk else ["equities", "sme"]
    fails = 0
    for idx in order:
        entries = []
        try:
            j = json.loads(cli.get("https://www.nseindia.com/api/integrated-filing-results?index=" + idx + "&symbol=" + q
                                   + "&period_ended=all&type=" + urllib.parse.quote("Integrated Filing- Financials"),
                                   referer="https://www.nseindia.com", accept="application/json", tries=2))
            rows = j if isinstance(j, list) else j.get("data", [])
            entries += [r for r in rows if "financial" in str(r.get("type") or "financial").lower()]
        except Exception:  # noqa: BLE001
            fails += 1
        time.sleep(0.8)
        picked = pick_annual(entries, month=month)
        per = {}
        for p in picked:
            per[p["basis"]] = per.get(p["basis"], 0) + 1
        if not picked or min(per.values()) < 2:
            # SME companies report half-yearly; their March half-year filing carries the full year too
            for period in (("Half-Yearly", "Annual") if idx == "sme" else ("Quarterly", "Annual")):
                try:
                    j = json.loads(cli.get("https://www.nseindia.com/api/corporates-financial-results?index=" + idx + "&symbol=" + q
                                           + "&period=" + period, referer="https://www.nseindia.com", accept="application/json", tries=2))
                    entries += j if isinstance(j, list) else j.get("data", [])
                except Exception:  # noqa: BLE001
                    fails += 1
                time.sleep(0.8)
                picked = pick_annual(entries, month=month)
                if picked and len(picked) >= 2:
                    break
        if entries:
            return entries, fails, idx
    return [], fails, None


def fy_label(d):
    return ("CY" if d.month == 12 else "FY") + str(d.year)[2:]


def update_company(cli, sym, meta):
    """Refresh one company's figures. Returns (status, info) where status is ok / none / fail.
    The year-end month is March for most companies; December (and June or September) are tried when a March
    filing doesn't carry a full year, and the month found is remembered."""
    path = os.path.join(FUND, fsafe(sym) + ".json")
    old = {}
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
        except Exception:  # noqa: BLE001
            old = {}
    ye = int(meta.get("ye") or old.get("ye") or 3)
    entries, fails, mk = listings(cli, sym, ye, meta.get("x") or old.get("mk"))
    if not entries:
        return ("fail" if fails >= 2 else "none"), old
    prev = {(y["basis"], y["fy"]): y for b in (old.get("bases") or {}).values() for y in b}
    months = [ye] + [m for m in (3, 12, 6, 9) if m != ye]
    bases = {}
    for month in months:
        picked = pick_annual(entries, month=month)
        if not picked:
            continue
        nofull = tried = 0
        for p in picked:
            fy = fy_label(p["to"])
            o = prev.get((p["basis"], fy))
            # XV: version of what is read from a filing; files read by an older version are read again
            # (2: excise duty; 3: net worth, borrowings and profit before exceptional items of SMEs, owners' share of profit, cash flow)
            if not (o and o.get("source") == p["xbrl"] and o.get("xv", 1) >= XV):
                tried += 1
                try:
                    blob = cli.get(p["xbrl"], referer="https://www.nseindia.com/", tries=2)
                    fig = parse_xbrl(blob)
                    o = {"fy": fig["fy"], "periodEnd": fig["periodEnd"], "basis": p["basis"], "filed": p["filed"],
                         "filing": ("Integrated filing" + (" (revised)" if p["revision"] else "")) if p["integ"] else ("Q4 filing" if p["q4"] else "Annual filing"),
                         "source": p["xbrl"], "x": fig["x"], "warn": fig["warn"], "xname": fig["name"], "xv": XV}
                except Exception as e:  # noqa: BLE001
                    if "no full-year" in str(e):
                        nofull += 1
                    else:
                        log(f"{sym}: {p['basis']} {fy} not read ({type(e).__name__}: {str(e)[:60]})")
                    o = prev.get((p["basis"], fy))
                time.sleep(0.8)
            if o:
                bases.setdefault(p["basis"], []).append(o)
        if bases:
            ye = month
            break
        if not (tried and nofull == tried):
            break  # failed for another reason: don't try other months
    if not bases:
        # listed during the year: no year-end filing on NSE yet. Use the latest year-to-date (at least six months)
        latest = {}
        for e in entries:
            xb = next((v for k, v in e.items() if isinstance(v, str) and "xbrl" in k.lower() and v.lower().endswith(".xml")), None)
            to = parse_date(e.get("toDate") or e.get("to_date") or e.get("qe_Date") or "")
            if not xb or not to:
                continue
            cons = str(e.get("consolidated") or "").lower()
            basis = "Standalone" if ("non" in cons or "standalone" in cons) else ("Consolidated" if "consol" in cons else "Standalone")
            if basis not in latest or to > latest[basis][0]:
                latest[basis] = (to, xb, e)
        for basis, (to, xb, e) in latest.items():
            try:
                fig = parse_xbrl(cli.get(xb, referer="https://www.nseindia.com/", tries=2), half=True)
                if fig.get("months", 12) >= 11:
                    continue
                fy27 = to.year + (1 if to.month > 3 else 0)
                bases.setdefault(basis, []).append({"fy": (f"H1FY{str(fy27)[2:]}" if fig["months"] == 6 else f"{fig['months']}mFY{str(fy27)[2:]}"),
                    "periodEnd": fig["periodEnd"], "basis": basis, "months": fig["months"], "filed": e.get("creation_Date") or e.get("broadcast_Date") or "",
                    "filing": "Integrated filing (part year)", "source": xb, "x": fig["x"], "warn": fig["warn"], "xname": fig["name"], "xv": XV})
            except Exception as ex:  # noqa: BLE001
                log(f"{sym}: {basis} part-year filing not read ({type(ex).__name__}: {str(ex)[:60]})")
            time.sleep(0.8)
        if bases:
            log(f"{sym}: no year-end filing on NSE; using the {next(iter(bases.values()))[0]['fy']} figures (margins and balance sheet only)")
    if not bases:
        return "none", old
    for b in bases:
        bases[b].sort(key=lambda y: y["periodEnd"], reverse=True)
        bases[b] = bases[b][:2]
    xname = next((y.get("xname") for b in bases.values() for y in b if y.get("xname")), None)
    mname = meta.get("n") or ""
    if xname and not xname.isupper():
        name = xname
    elif mname and not mname.isupper():
        name = mname
    else:
        name = (xname or mname or sym).title()
    out = {"sym": sym, "name": name, "industry": meta.get("i", ""), "ye": ye, "mk": mk,
           "checked": dt.datetime.now(IST).isoformat(timespec="minutes"), "bases": bases}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
    return "ok", out


def reread(cli, budget, sme_only=False):
    """Read again, from their saved addresses, the filings read by an older version of this job: SMEs first.
    Returns (companies still waiting, companies done in this run)."""
    files = []
    for p in sorted(os.listdir(FUND)):
        if p == "index.json" or not p.endswith(".json"):
            continue
        try:
            with open(os.path.join(FUND, p), encoding="utf-8") as f:
                j = json.load(f)
        except Exception:  # noqa: BLE001
            continue
        if j.get("mk") not in ("sme", "equities") or (sme_only and j.get("mk") != "sme"):
            continue
        old = [y for ys in j.get("bases", {}).values() for y in ys if y.get("xv", 1) < XV and str(y.get("source", "")).endswith(".xml")]
        if old:
            files.append((0 if j["mk"] == "sme" else 1, p, j, old))
    files.sort(key=lambda t: t[:2])
    t0, n, bad, run = time.time(), 0, 0, 0
    for _, p, j, old in files:
        if time.time() - t0 > budget or run >= 10:
            break
        for y in old:
            try:
                fig = parse_xbrl(cli.get(y["source"], referer="https://www.nseindia.com/", tries=2, timeout=30), half=bool(y.get("months")))
                run = 0
                if fig["periodEnd"] == y["periodEnd"]:
                    y.update(x=fig["x"], warn=fig["warn"], xv=XV)
                else:
                    y["xv"] = XV
            except Exception as e:  # noqa: BLE001
                bad += 1
                run += 1
                if isinstance(e, (ValueError, ET.ParseError)):
                    y["xv"] = XV
            time.sleep(0.25)
        with open(os.path.join(FUND, p), "w", encoding="utf-8") as f:
            json.dump(j, f, ensure_ascii=False, separators=(",", ":"))
        n += 1
    left = max(0, len(files) - n)
    if files:
        log(f"Filings read again with the newer reader: {n} companies ({bad} files not reachable), {left} companies still to do")
    return left, n


# exchange-traded and index funds trade like shares but never file company results
FUND_RE = re.compile(r"^[A-Z0-9_]+AMC\b(?:\s*-|\s+[A-Z0-9]+$)|\bETF\b|\bBEES\b|\bINAV\b|\bFOF\b|-\s*[A-Z0-9]*(?:ETF|BEES)\d*\s*$", re.I)


def is_fund(sym, name):
    if re.search(r"\b(?:Limited|Ltd\.?)\s*$", name or "", re.I):
        return False
    return bool(FUND_RE.search(name or "")) or bool(re.search(r"(?:ETF|BEES|IETF)\d*$", sym or ""))


def universe(cli, prices):
    """Every NSE equity in today's price file, with industries from NSE's Nifty Total Market list."""
    uni, ind = {}, {}
    try:
        rows = read_csv(cli.get("https://nsearchives.nseindia.com/content/indices/ind_niftytotalmarket_list.csv",
                                referer="https://www.nseindia.com/", tries=2).decode("utf-8", "replace"))
        for r in rows:
            if r.get("Symbol"):
                ind[r["Symbol"]] = (r.get("Industry", ""), r.get("Company Name", ""))
        log(f"Industry list: {len(ind)} companies (Nifty Total Market)")
    except Exception as e:  # noqa: BLE001
        log(f"Industry list not reachable ({type(e).__name__}); industries kept from earlier runs")
    for sym, v in ((prices or {}).get("prices") or {}).items():
        if is_fund(sym, v.get("n")):
            continue
        uni[sym] = {"n": v.get("n") or sym, "i": "", "s": v.get("s", "")}
    for sym, (i, n) in ind.items():
        uni.setdefault(sym, {"n": n, "i": ""})
        uni[sym]["i"] = i
        if n:
            uni[sym]["n"] = n
    return uni, set(ind)


# ---------------------------------------------------------------- SEBI: red herring prospectuses
SEBI = "https://www.sebi.gov.in"


def sebi_rows(doc):
    rows = []
    for r in re.findall(r"<tr[^>]*>(.*?)</tr>", doc, re.S):
        tds = re.findall(r"<td[^>]*>(.*?)</td>", r, re.S)
        href = re.search(r'href=["\'](https://www\.sebi\.gov\.in/[^"\']+)["\']', r)
        if len(tds) < 2 or not href:
            continue
        date = re.sub(r"<[^>]+>", "", tds[0]).strip()
        title = re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", tds[1]))).strip()   # "F&amp;B", "Investor&#39;s"
        rows.append({"date": date, "title": title, "page": href.group(1)})
    return rows


def fetch_sebi_rhps(cli, max_pages=4, max_details=40):
    """Red herring prospectuses filed with the RoC, as SEBI lists them: date, company, document page and PDF address."""
    path = os.path.join(DATA, "rhps.json")
    try:
        with open(path, encoding="utf-8") as f:
            store = json.load(f)
    except Exception:  # noqa: BLE001
        store = {"items": []}
    known = {i["page"]: i for i in store.get("items", [])}
    rows = []
    try:
        # SEBI's page loads its list with a call of its own; the first page of the plain address comes back empty
        for n in range(max_pages):
            data = urllib.parse.urlencode({"nextValue": str(n), "next": "n", "search": "", "fromDate": "", "toDate": "",
                                           "fromYear": "", "toYear": "", "deptId": "", "sid": "3", "ssid": "15", "smid": "11",
                                           "ssidhidden": "15", "intmid": "-1", "sText": "Public Issues",
                                           "ssText": "Red Herring Documents filed with ROC", "smText": "", "doDirect": "-1"}).encode()
            req = urllib.request.Request(SEBI + "/sebiweb/ajax/home/getnewslistinfo.jsp", data=data, headers={
                "User-Agent": UA, "Referer": SEBI + "/", "Content-Type": "application/x-www-form-urlencoded",
                "X-Requested-With": "XMLHttpRequest"})
            with urllib.request.urlopen(req, timeout=40) as r:
                got = sebi_rows(r.read().decode("utf-8", "replace"))
            rows += got
            if got and all(x["page"] in known for x in got):
                break
            time.sleep(1)
        if not rows:
            log("SEBI listing came back empty; RHP list kept from earlier runs")
    except Exception as e:  # noqa: BLE001
        log(f"SEBI listing not reachable ({type(e).__name__}); RHP list kept from earlier runs")

    def pdf_of(page):
        """The document's own address, from its page on SEBI's site."""
        d = cli.get(page, referer=SEBI + "/", accept="text/html").decode("utf-8", "replace")
        d = urllib.parse.unquote(d)
        m = re.search(r"(https://www\.sebi\.gov\.in/sebi_data/attachdocs/[^\"'\s>&]+?\.pdf)", d, re.I) or re.search(
            r"[\"'=](/?sebi_data/attachdocs/[^\"'\s>&]+?\.pdf)", d, re.I)
        return None if not m else m.group(1) if m.group(1).startswith("http") else SEBI + "/" + m.group(1).lstrip("/")

    # documents whose address wasn't found before are asked again
    for i in [i for i in known.values() if not i.get("pdf") and i.get("tries", 0) < 6][:8]:
        try:
            i["pdf"] = pdf_of(i["page"])
        except Exception:  # noqa: BLE001
            pass
        if i["pdf"]:
            i["id"] = os.path.basename(i["pdf"]).rsplit(".", 1)[0]
            i.pop("tries", None)
        else:
            i["tries"] = i.get("tries", 0) + 1
        time.sleep(0.8)
    new = 0
    for r in rows:
        if r["page"] in known:
            continue
        t = r["title"]
        if not re.search(r"\bRHP\b|Red Herring|Addendum|Corrigendum", t, re.I):
            continue
        co = re.split(r"\s*[–-]\s*(?=(?:RHP|Red Herring|Corrigendum|Addendum|Abridged))|\s*:\s*|\s+[–-]\s+", t)[0].strip()
        item = {"date": r["date"], "title": t[:200], "company": co[:120], "page": r["page"], "pdf": None, "id": None,
                "kind": "corrigendum" if re.search(r"corrigendum", t, re.I) else "addendum" if re.search(r"addendum", t, re.I) else "rhp"}
        if r["page"].lower().endswith(".pdf"):
            item["pdf"] = r["page"]
        elif new < max_details:
            try:
                item["pdf"] = pdf_of(r["page"])
                time.sleep(0.8)
            except Exception:  # noqa: BLE001
                pass
        else:
            continue  # the next run fetches the rest
        if item["pdf"]:
            item["id"] = os.path.basename(item["pdf"]).rsplit(".", 1)[0]
        known[r["page"]] = item
        new += 1
    def key(i):
        try:
            return dt.datetime.strptime(i["date"], "%b %d, %Y")
        except ValueError:
            return dt.datetime.min
    items = sorted(known.values(), key=key, reverse=True)[:600]
    store = {"updated": dt.datetime.now(IST).isoformat(timespec="minutes"), "source": SEBI + "/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=11", "items": items}
    with open(path, "w", encoding="utf-8") as f:
        json.dump(store, f, ensure_ascii=False, indent=0)
    log(f"SEBI: {new} new RHP filings listed ({len(items)} in total)")


def main():
    os.makedirs(FUND, exist_ok=True)
    budget = float(os.environ.get("FUND_BUDGET", "2400"))
    t0 = time.time()
    cli = Client()

    try:
        with open(os.path.join(DATA, "prices.json"), encoding="utf-8") as f:
            have_prices = json.load(f)
        since = dt.date.fromisoformat(have_prices["date"])
    except Exception:  # noqa: BLE001
        have_prices, since = None, None
    prices = fetch_prices(cli, since)
    # companies added by hand (BSE-only listings, data/manual.json) keep their price and place in the list
    manual = {}
    try:
        with open(os.path.join(DATA, "manual.json"), encoding="utf-8") as f:
            manual = json.load(f).get("companies") or {}
    except Exception:  # noqa: BLE001
        pass
    if prices:
        bse = fetch_bse_manual(cli, manual)
        for sym, m in manual.items():
            if m.get("price") and sym not in prices["prices"]:
                pr = dict(m["price"])
                if sym in bse:
                    pr.update(bse[sym])
                prices["prices"][sym] = pr
    if prices:
        with open(os.path.join(DATA, "prices.json"), "w", encoding="utf-8") as f:
            json.dump(prices, f, ensure_ascii=False, separators=(",", ":"))
    else:
        log(f"No newer price file than {since}; data/prices.json kept" if since else "No price file could be downloaded")
        prices = have_prices

    try:
        fetch_sebi_rhps(cli)
    except Exception as e:  # noqa: BLE001
        log(f"SEBI RHP list not updated ({type(e).__name__})")

    idx_path = os.path.join(FUND, "index.json")
    try:
        with open(idx_path, encoding="utf-8") as f:
            index = json.load(f)
    except Exception:  # noqa: BLE001
        index = {"items": {}}
    items = index.setdefault("items", {})
    if index.get("ver", 1) < 2:
        # the reader now handles banks and non-March year-ends: check again those that had no figures
        for v in items.values():
            if not v.get("f"):
                v.pop("ck", None)
        index["ver"] = 2
    if index.get("ver", 1) < 3:
        # NSE Emerge (SME) companies are now asked for under the SME listing: check again those without figures
        for v in items.values():
            if not v.get("f"):
                v.pop("ck", None)
        index["ver"] = 3
    if index.get("ver", 1) < 4:
        # part-year filings (companies listed during the year) are now read: check again those without figures
        for v in items.values():
            if not v.get("f"):
                v.pop("ck", None)
        index["ver"] = 4

    uni, big = universe(cli, prices)
    for sym, m in manual.items():
        if m.get("item"):
            items[sym] = dict(m["item"])
    for sym in [s for s, v in items.items() if not v.get("f") and is_fund(s, v.get("n"))]:
        items.pop(sym, None)
    for sym, m in uni.items():
        it = items.setdefault(sym, {})
        if not it.get("f") or not it.get("n"):
            it["n"] = m["n"]
        if m["i"]:
            it["i"] = m["i"]
    cfg = {}
    try:
        with open(os.path.join(DATA, "peers.json"), encoding="utf-8") as f:
            cfg = json.load(f)
    except Exception:  # noqa: BLE001
        pass
    wanted = {c.get("nse") for s in (cfg.get("sets") or {}).values() for c in s if c.get("nse")}
    for s in (cfg.get("extra") or []):
        wanted.add(s)

    try:
        nse_session(cli)
    except Exception as e:  # noqa: BLE001
        log(f"NSE home page not reachable ({type(e).__name__}); asking the listings directly")

    now = dt.datetime.now(IST)
    min_age = dt.timedelta(hours=float(os.environ.get("FUND_MIN_AGE_H", "20")))

    def age_key(sym):
        ck = items.get(sym, {}).get("ck")
        return ck or ""

    def due(sym):
        ck = items.get(sym, {}).get("ck")
        if not ck:
            return True
        try:
            return now - dt.datetime.fromisoformat(ck) >= min_age
        except ValueError:
            return True

    pool = [s for s in items if s in uni or s in wanted]
    # main-board companies before SME ones (NSE Emerge files half-yearly, under its own listing)
    def sme(sym):
        return items[sym].get("x") == "sme" or (uni.get(sym) or {}).get("s") in ("SM", "ST")
    order = sorted(pool, key=lambda s: (0 if s in wanted else 1, 0 if not items[s].get("ck") else 1,
                                        1 if sme(s) else 0, 0 if s in big else 1, age_key(s), s))
    done = ok = none = fail = 0
    streak = 0
    for sym in order:
        if time.time() - t0 > budget:
            break
        if not due(sym):
            continue
        status, out = update_company(cli, sym, {"n": items[sym].get("n"), "i": items[sym].get("i", ""), "ye": items[sym].get("ye"), "x": items[sym].get("x")})
        it = items[sym]
        if status == "fail":
            fail += 1
            streak += 1
            if streak >= 12:
                log("NSE stopped answering (12 companies in a row); ending this run, the rest wait for the next one")
                break
            continue
        streak = 0
        it["ck"] = now.isoformat(timespec="minutes")
        done += 1
        if status == "ok":
            ok += 1
            b = out["bases"]
            latest = max((y["periodEnd"] for v in b.values() for y in v), default="")
            it["fy"] = (("CY" if latest[5:7] == "12" else "FY") + latest[2:4]) if latest else ""
            if out.get("ye") and out["ye"] != 3:
                it["ye"] = out["ye"]
            if out.get("mk") == "sme":
                it["x"] = "sme"
            it["b"] = "".join(k[0] for k in sorted(b))
            it["f"] = "data/fund/" + fsafe(sym) + ".json"
            pref = b.get("Consolidated") or b.get("Standalone") or []
            if pref and pref[0].get("months", 12) < 11:
                it["fy"] = pref[0]["fy"]
                it.pop("r", None)
            elif pref and pref[0]["x"].get("rev") is not None:
                it["r"] = round(pref[0]["x"]["rev"])
            if out.get("name"):
                it["n"] = out["name"]
        else:
            none += 1
            it.pop("f", None) if not os.path.exists(os.path.join(FUND, fsafe(sym) + ".json")) else None
    # filings read by an older version of the reader: read them again in the time that is left (at least 10 minutes)
    left = again = 0
    if streak < 12:
        try:
            left, again = reread(cli, max(600.0, budget - (time.time() - t0)))
        except Exception as e:  # noqa: BLE001
            log(f"Reading filings again stopped ({type(e).__name__})")
    index["rereadLeft"], index["rereadDone"] = left, again
    have = sum(1 for v in items.values() if v.get("f"))
    checked = sum(1 for v in items.values() if v.get("ck"))
    log(f"Companies this run: {done} checked ({ok} with figures, {none} without year-end XBRL), {fail} not reachable. "
        f"In total {have} companies have figures; {checked} of {len(pool)} checked at least once.")
    index["updated"] = now.isoformat(timespec="minutes")
    index["total"] = len(pool)
    index["checked"] = checked
    index["have"] = have
    index["lastRunChecked"] = done
    index["log"] = LOG[-60:]
    with open(idx_path, "w", encoding="utf-8") as f:
        json.dump(index, f, ensure_ascii=False, separators=(",", ":"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
