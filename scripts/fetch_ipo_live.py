"""Live IPO data from NSE's public IPO pages: open and upcoming issues (dates, price band, type) and, for open issues,
category-wise subscription (QIB, NII, retail, employees, total). Written to data/ipo-live.json for the dashboard.
Exchange figures only; nothing from third-party sites."""
import datetime as dt, json, os, re, sys
sys.path.insert(0, os.path.dirname(__file__))
from fetch_peer_data import Client

OUT = "data/ipo-live.json"
NSE = "https://www.nseindia.com"
REF = NSE + "/market-data/all-upcoming-issues-ipo"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def jget(cli, path):
    return json.loads(cli.get(NSE + path, referer=REF, accept="application/json", tries=3).decode("utf-8", "replace"))


def fnum(x):
    try:
        v = float(str(x).replace(",", ""))
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def band(s):
    n = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", str(s or ""))]
    return {"lo": n[0], "hi": n[-1]} if n else None


def date(s):
    try:
        return dt.datetime.strptime(str(s).strip(), "%d-%b-%Y").date().isoformat()
    except ValueError:
        return None


# category rows → keys the dashboard uses ("times subscribed" = bid ÷ offered/reserved)
CATS = [("qib", r"^Qualified Institutional Buyers"), ("bnii", r"^Non Institutional Investors\s*\(Bid amount of more than Ten Lakh"),
        ("snii", r"^Non Institutional Investors\s*\(Bid amount of more than Two Lakh"), ("nii", r"^Non Institutional Investors\s*$"),
        ("retail", r"^(?:Retail Individual Investors|Individual Investors)"), ("emp", r"^Employees?\b"), ("sh", r"^Shareholders?\b"), ("total", r"^Total\b")]


def subscription(rows):
    out = {}
    for r in rows:
        name = str(r.get("category", "")).strip()
        times = fnum(r.get("noOfTotalMeant") or r.get("noOfTime"))
        offered, bid = fnum(r.get("noOfShareOffered") or r.get("noOfSharesOffered")), fnum(r.get("noOfSharesBid") or r.get("noOfsharesBid"))
        if times is None and offered and bid is not None:
            times = bid / offered
        for k, rx in CATS:
            if k not in out and re.search(rx, name, re.I) and times is not None:
                out[k] = round(times, 2)
                break
    return out


def main():
    cli = Client()
    cli.get(REF, referer=NSE + "/", accept="text/html", tries=2)  # session cookie
    now = dt.datetime.now(IST)
    issues = []
    for status, path in (("open", "/api/ipo-current-issue"), ("upcoming", "/api/all-upcoming-issues?category=ipo")):
        try:
            rows = jget(cli, path)
        except Exception as e:  # noqa: BLE001
            print(f"{path}: not available ({type(e).__name__})")
            continue
        for r in rows if isinstance(rows, list) else []:
            sym = r.get("symbol")
            if not sym:
                continue
            it = {"sym": sym, "name": r.get("companyName"), "series": r.get("series"), "type": r.get("issueType"),
                  "open": date(r.get("issueStartDate")), "close": date(r.get("issueEndDate")), "band": band(r.get("issuePrice")),
                  "status": status}
            if status == "open":
                try:
                    j = jget(cli, "/api/ipo-active-category?symbol=" + sym)
                    rows2 = [x for x in j.get("dataList", []) if x.get("srNo") != "Sr.No."]
                    it["sub"] = subscription(rows2)
                    it["subAt"] = now.isoformat(timespec="minutes")
                    it["subSrc"] = "NSE, bids on NSE and BSE combined" if j.get("dataList") else "NSE"
                except Exception as e:  # noqa: BLE001
                    print(f"{sym}: subscription not available ({type(e).__name__})")
                if "sub" not in it or "total" not in it["sub"]:
                    t = fnum(r.get("noOfTotalMeantcons")) or fnum(r.get("noOfTime"))
                    if t is not None:
                        it.setdefault("sub", {})["total"] = round(t, 2)
            issues.append(it)
            print(sym, it["status"], it.get("band"), it.get("sub"))
    if not issues:
        print("No issues read; keeping the previous file")
        return
    json.dump({"checked": now.isoformat(timespec="minutes"), "source": "NSE public IPO pages", "issues": issues},
              open(OUT, "w"), ensure_ascii=False, indent=0)


if __name__ == "__main__":
    main()
