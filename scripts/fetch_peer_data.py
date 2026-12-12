#!/usr/bin/env python3
"""
IPOView peer data fetcher (runs on GitHub Actions; standard library only).

1. Prices: downloads the latest official end-of-day price file ("bhavcopy")
   from NSE, falling back to BSE, and writes data/prices.json.
2. Results: for every company listed in data/peers.json, finds the latest
   annual financial results filed with NSE (the filing for the period ending
   in March, which contains the full financial year) and saves the XBRL file
   for each basis (consolidated and standalone) in data/results/.
   data/results/index.json lists what was saved and where it came from.

Nothing is estimated: files are saved exactly as the exchange published them.
If a download fails, the previous files are kept and the failure is logged.
"""
import csv, datetime as dt, gzip, http.cookiejar, io, json, os, re, sys, time, urllib.parse, urllib.request, zipfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DATA = os.path.join(ROOT, "data")
RES = os.path.join(DATA, "results")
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
def fetch_prices(cli):
    """Latest NSE bhavcopy (UDiFF format), else BSE. Returns dict or None."""
    for d in weekdays_back(8):
        ymd = d.strftime("%Y%m%d")
        url = f"https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{ymd}_F_0000.csv.zip"
        try:
            rows = read_csv(first_csv_in_zip(cli.get(url, referer="https://www.nseindia.com/")))
        except Exception as e:  # noqa: BLE001
            log(f"NSE bhavcopy {ymd}: not available ({type(e).__name__})")
            continue
        out = {}
        for r in rows:
            if r.get("SctySrs") not in ("EQ", "BE", "BZ", "SM", "ST"):
                continue
            try:
                out[r["TckrSymb"]] = {"c": float(r["ClsPric"]), "isin": r.get("ISIN", ""), "n": r.get("FinInstrmNm", "")}
            except (KeyError, ValueError):
                continue
        if out:
            log(f"NSE bhavcopy {ymd}: {len(out)} prices")
            return {"exchange": "NSE", "date": d.isoformat(), "source": url, "prices": out}
    for d in weekdays_back(8):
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
        if out:
            log(f"BSE bhavcopy {ymd}: {len(out)} prices")
            return {"exchange": "BSE", "date": d.isoformat(), "source": url, "prices": out}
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


def pick_annual(entries, keep=2):
    """From NSE results listings, keep the latest filings for periods ending in March (the financial year end),
    per basis (consolidated / standalone), newest first. A fourth-quarter filing is preferred to the annual one for
    the same year: it carries both this year's and last year's full-year figures."""
    groups = {}
    for e in entries:
        xbrl = next((v for k, v in e.items() if isinstance(v, str) and "xbrl" in k.lower() and v.lower().endswith(".xml")), None)
        if not xbrl:
            continue
        to = parse_date(e.get("toDate") or e.get("to_date") or e.get("qe_Date") or "")
        if not to or to.month != 3:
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


def fetch_results(cli, company):
    sym = company.get("nse")
    if not sym:
        log(f"{company.get('name')}: no NSE symbol in peers.json, skipped")
        return []
    entries = []
    # since early 2025, results are filed as "Integrated Filing - Financials"; older years are in the results listing
    url = ("https://www.nseindia.com/api/integrated-filing-results?index=equities&symbol=" + urllib.parse.quote(sym)
           + "&period_ended=all&type=" + urllib.parse.quote("Integrated Filing- Financials"))
    try:
        j = json.loads(cli.get(url, referer="https://www.nseindia.com", accept="application/json"))
        rows = j if isinstance(j, list) else j.get("data", [])
        entries += [r for r in rows if "financial" in str(r.get("type") or "financial").lower()]
    except Exception as e:  # noqa: BLE001
        log(f"{sym}: integrated filings list failed: {type(e).__name__}")
    time.sleep(1)
    for period in ("Annual", "Quarterly"):
        url = ("https://www.nseindia.com/api/corporates-financial-results?index=equities&symbol="
               + urllib.parse.quote(sym) + "&period=" + period)
        try:
            j = json.loads(cli.get(url, referer="https://www.nseindia.com", accept="application/json"))
            entries += j if isinstance(j, list) else j.get("data", [])
        except Exception as e:  # noqa: BLE001
            log(f"{sym}: results list ({period}) failed: {type(e).__name__}")
        time.sleep(1)
    saved = []
    for p in pick_annual(entries):
        fy = f"FY{str(p['to'].year)[2:]}"
        fname = f"{sym}_{p['basis']}_{fy}.xml"
        path = os.path.join(RES, fname)
        try:
            blob = cli.get(p["xbrl"], referer="https://www.nseindia.com/")
            if b"<" not in blob[:200]:
                raise ValueError("not XML")
            with open(path, "wb") as f:
                f.write(blob)
            saved.append({"name": company.get("name", sym), "nse": sym, "basis": p["basis"], "fy": fy,
                          "periodEnd": p["to"].isoformat(), "filed": p["filed"], "filing": ("Integrated filing" + (" (revised)" if p["revision"] else "")) if p["integ"] else ("Q4 (includes full year)" if p["q4"] else "Annual"),
                          "file": "data/results/" + fname, "source": p["xbrl"]})
            log(f"{sym}: saved {p['basis']} {fy} ({'integrated' + (' revised' if p['revision'] else '') if p['integ'] else ('Q4' if p['q4'] else 'annual')} filing)")
        except Exception as e:  # noqa: BLE001
            log(f"{sym}: XBRL download failed ({p['basis']} {fy}): {type(e).__name__}")
        time.sleep(1)
    if not saved:
        log(f"{sym}: no March filing with XBRL found this run; earlier files, if any, are kept")
    return saved


def main():
    os.makedirs(RES, exist_ok=True)
    cfg_path = os.path.join(DATA, "peers.json")
    cfg = json.load(open(cfg_path, encoding="utf-8")) if os.path.exists(cfg_path) else {"sets": {}}
    companies = {}
    for items in cfg.get("sets", {}).values():
        for c in items:
            if c.get("nse"):
                companies[c["nse"]] = c
    cli = Client()

    prices = fetch_prices(cli)
    if prices:
        json.dump(prices, open(os.path.join(DATA, "prices.json"), "w", encoding="utf-8"), separators=(",", ":"))
    else:
        log("No price file could be downloaded; data/prices.json left unchanged")

    idx_path = os.path.join(RES, "index.json")
    index = json.load(open(idx_path, encoding="utf-8")) if os.path.exists(idx_path) else {"items": []}
    try:
        nse_session(cli)
    except Exception as e:  # noqa: BLE001
        # NSE's home page refuses GitHub's servers, but the results listing still answers directly
        log(f"NSE home page not reachable ({type(e).__name__}); asking the results listing directly")
    for sym, c in companies.items():
        got = fetch_results(cli, c)
        if got:
            keys = {(g["basis"], g["fy"]) for g in got}
            index["items"] = [i for i in index["items"] if not (i.get("nse") == sym and (i.get("basis"), i.get("fy")) in keys)] + got
            # keep only the latest two years per basis for this company; older files are removed
            mine = sorted([i for i in index["items"] if i.get("nse") == sym], key=lambda i: i.get("periodEnd") or i.get("fy"), reverse=True)
            keep, seen = [], {}
            for i in mine:
                seen[i["basis"]] = seen.get(i["basis"], 0) + 1
                if seen[i["basis"]] <= 2:
                    keep.append(i)
                else:
                    try:
                        os.remove(os.path.join(ROOT, i["file"]))
                    except OSError:
                        pass
            index["items"] = [i for i in index["items"] if i.get("nse") != sym] + keep
        time.sleep(1.5)
    index["updated"] = dt.datetime.now(IST).isoformat(timespec="minutes")
    index["log"] = LOG[-200:]
    json.dump(index, open(idx_path, "w", encoding="utf-8"), indent=1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
