"""Live IPO data from NSE's public IPO pages: open and upcoming issues (dates, price band, lot size, type) and, for open
issues, category-wise subscription (QIB, NII, retail, employees, total). Issues that have closed stay in the file for
KEEP_CLOSED days with their final subscription, so an RHP opened after the bidding still fills by itself.
Written to data/ipo-live.json for the dashboard. Also the company's anchor allocation letter, from the "Anchor Allocation Report" on NSE's issue page, saved to the
anchor-files branch so the dashboard can load it by itself. Exchange documents only; nothing from third-party sites."""
import datetime as dt, io, json, os, re, sys, urllib.parse, zipfile
sys.path.insert(0, os.path.dirname(__file__))
from fetch_peer_data import Client

OUT = "data/ipo-live.json"
NSE = "https://www.nseindia.com"
REF = NSE + "/market-data/all-upcoming-issues-ipo"
IST = dt.timezone(dt.timedelta(hours=5, minutes=30))
ANCH = os.environ.get("ANCH_DIR", "")      # folder holding the anchor-files branch (the workflow sets it)
KEEP_DAYS = 60                              # letters are kept this long after they were fetched
KEEP_CLOSED = 45                            # closed issues stay in the file this many days after the last day of bidding
FINAL = 2                                   # hours after 5 pm on the last day of bidding when NSE's figures stop changing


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
        # SME issues: NSE leaves the reserved shares at 0, so its category "times" read 0.00; use the issue's overall figure
        if not (offered and offered > 0):
            times = None
        for k, rx in CATS:
            if k not in out and re.search(rx, name, re.I) and times is not None:
                out[k] = round(times, 2)
                break
    return out


DETAIL = {}


def detail(cli, it):
    """The facts on the issue's own NSE page (asked once per run): a list of {title, value}."""
    sym = it["sym"]
    if sym not in DETAIL:
        series = "SME" if str(it.get("series") or "").upper() == "SME" else "EQ"
        try:
            d = jget(cli, f"/api/ipo-detail?symbol={urllib.parse.quote(sym)}&series={series}")
            DETAIL[sym] = (d.get("issueInfo") or {}).get("dataList") or []
        except Exception as e:  # noqa: BLE001
            print(f"{sym}: issue page not available ({type(e).__name__})")
            DETAIL[sym] = []
    return DETAIL[sym]


def lot_size(rows):
    """Shares in one lot, from the issue page ("35 Equity Shares and in multiples thereof"). An RHP leaves it blank."""
    for x in rows:
        if re.search(r"lot size|bid lot|market lot|minimum bid (?:quantity|lot)|min\.? bid", str(x.get("title") or ""), re.I):
            m = re.search(r"\d[\d,]*", str(x.get("value") or ""))
            n = int(m.group(0).replace(",", "")) if m else 0
            if 0 < n < 1_000_000:
                return n
    return None


def read_bids(cli, it, now):
    """Category-wise subscription of one issue. NSE keeps answering for some weeks after the bidding has closed."""
    try:
        j = jget(cli, "/api/ipo-active-category?symbol=" + urllib.parse.quote(it["sym"]))
    except Exception as e:  # noqa: BLE001
        print(f"{it['sym']}: subscription not available ({type(e).__name__})")
        return False
    sub = subscription([x for x in j.get("dataList", []) if x.get("srNo") != "Sr.No."])
    if not sub:
        return False
    it["sub"], it["subAt"] = sub, now.isoformat(timespec="minutes")
    it["subSrc"] = "NSE, bids on NSE and BSE combined"
    return True


def after_close(it, now):
    """Hours since 5 pm on the last day of bidding (negative while bidding is on); None without a date."""
    try:
        end = dt.datetime.fromisoformat(it["close"] + "T17:00:00").replace(tzinfo=IST)
    except (KeyError, TypeError, ValueError):
        return None
    return (now - end).total_seconds() / 3600


def carry(cli, old, have, read, now):
    """What the last file had and NSE's lists no longer show: issues that have closed (kept with their final figures), and
    everything on a list NSE refused this time. An issue that vanishes before its closing day was withdrawn and is dropped."""
    out = []
    for it in old:
        if it["sym"] in have:
            continue
        h = after_close(it, now)
        if h is None or h > KEEP_CLOSED * 24:
            continue
        if h < 0:
            if not read.get(it.get("status")):
                out.append(it)
            continue
        out.append(close_out(cli, {**it, "status": "closed"}, h, now))
    return out


def close_out(cli, it, h, now):
    """The final bid figures of an issue that has closed, asked for until NSE gives them (three times for an old one)."""
    # SME issues: NSE gives no figures by category, and an earlier version of this job saved them as zeros
    if it.get("sub") and not any(it["sub"].values()):
        for k in ("sub", "subAt", "subSrc"):
            it.pop(k, None)
    if not it.get("final") and (h <= 240 or it.get("tries", 0) < 3):
        if read_bids(cli, it, now) and h >= FINAL:
            it["final"] = True
            it.pop("tries", None)
        elif h > 240:
            it["tries"] = it.get("tries", 0) + 1
        print(it["sym"], "closed", it.get("band"), it.get("sub"), "final" if it.get("final") else "")
    return it


def missed(cli, have, now):
    """Issues that closed in the last KEEP_CLOSED days and never reached this file, from NSE's list of past issues."""
    out = []
    try:
        rows = jget(cli, "/api/public-past-issues")
    except Exception as e:  # noqa: BLE001
        print(f"Past issues: not available ({type(e).__name__})")
        return None
    for r in rows if isinstance(rows, list) else []:
        sym, close, listed = r.get("symbol"), date(str(r.get("ipoEndDate") or "").title()), date(str(r.get("listingDate") or "").title())
        if r.get("securityType") not in ("Equity", "SME") or not sym or sym in have or not close:
            continue
        # listed long after the bidding: a move between boards or another security of an older company
        if listed and (dt.date.fromisoformat(listed) - dt.date.fromisoformat(close)).days > 25:
            continue
        it = {"sym": sym, "name": r.get("company") or r.get("companyName"), "series": "SME" if r["securityType"] == "SME" else "EQ",
              "type": r.get("issueType"), "open": date(str(r.get("ipoStartDate") or "").title()), "close": close,
              "band": band(re.sub(r"(?i)rs\.?", " ", str(r.get("priceRange") or ""))), "status": "closed"}
        h = after_close(it, now)
        if h is None or not 0 <= h <= KEEP_CLOSED * 24:
            continue
        have.add(sym)
        out.append(close_out(cli, it, h, now))
    return out


def anchor_letter(cli, it, man, now):
    """Save the issue's anchor letter once NSE posts it (the zip under "Anchor Allocation Report"); returns its file name."""
    sym = it["sym"]
    if sym in man:
        return man[sym]["file"]
    url = None
    for x in detail(cli, it):
        if re.search(r"anchor\s+allocation", str(x.get("title") or ""), re.I) and re.match(r"https?://", str(x.get("value") or "")):
            url = x["value"]
    if not url:
        return None
    try:
        b = cli.get(url, referer=NSE + "/", accept="*/*", tries=2)
    except Exception as e:  # noqa: BLE001
        print(f"{sym}: anchor report not downloadable yet ({type(e).__name__})")
        return None
    data, ext = None, None
    if b[:4] == b"%PDF":
        data, ext = b, "pdf"
    else:
        try:
            z = zipfile.ZipFile(io.BytesIO(b))
            files = [n for n in z.namelist() if re.search(r"\.(pdf|xlsx?|csv)$", n, re.I)]
            files.sort(key=lambda n: (not n.lower().endswith(".pdf"), -z.getinfo(n).file_size))
            if files:
                data, ext = z.read(files[0]), files[0].rsplit(".", 1)[1].lower()
        except zipfile.BadZipFile:
            pass
    if not data or len(data) > 15_000_000:
        print(f"{sym}: anchor report has no letter in it")
        return None
    fn = f"{sym}.{ext}"
    open(os.path.join(ANCH, fn), "wb").write(data)
    man[sym] = {"file": fn, "name": it.get("name"), "src": url, "fetched": now.isoformat(timespec="minutes"), "bytes": len(data)}
    print(f"{sym}: anchor letter saved ({len(data) // 1024} KB)")
    return fn


def anchors(cli, issues, now):
    if not ANCH:
        return
    os.makedirs(ANCH, exist_ok=True)
    mp = os.path.join(ANCH, "index.json")
    man = json.load(open(mp)) if os.path.exists(mp) else {}
    for it in issues:
        # after the bidding only the letters already saved are used
        fn = (man.get(it["sym"]) or {}).get("file") if it.get("status") == "closed" else anchor_letter(cli, it, man, now)
        if fn:
            it["anchor"] = fn
    # drop letters older than KEEP_DAYS
    cut = (now - dt.timedelta(days=KEEP_DAYS)).isoformat()
    for sym in [k for k, v in man.items() if v.get("fetched", "") < cut]:
        try:
            os.remove(os.path.join(ANCH, man[sym]["file"]))
        except OSError:
            pass
        del man[sym]
    json.dump(man, open(mp, "w"), ensure_ascii=False, indent=0)


def warm_up(cli):
    """NSE needs a session cookie first; it sometimes refuses a page for a while (HTTP 403), so try a few pages, never fatal."""
    for page in (REF, NSE + "/", NSE + "/market-data/new-stock-exchange-listings-today"):
        try:
            cli.get(page, referer=NSE + "/", accept="text/html", tries=2)
            return True
        except Exception as e:  # noqa: BLE001
            print(f"NSE refused {page} ({type(e).__name__}); trying another page")
    return False


def stale(hours):
    """The saved data is older than this many hours (the job then fails, so GitHub tells you)."""
    try:
        t = dt.datetime.fromisoformat(json.load(open(OUT))["checked"])
        return (dt.datetime.now(IST) - t).total_seconds() > hours * 3600
    except Exception:  # noqa: BLE001
        return True


def main():
    cli = Client()
    warm_up(cli)
    now = dt.datetime.now(IST)
    try:
        last = json.load(open(OUT))
    except Exception:  # noqa: BLE001
        last = {}
    old = last.get("issues") or []
    was = {i["sym"]: i for i in old}
    issues, read = [], {}
    for status, path in (("open", "/api/ipo-current-issue"), ("upcoming", "/api/all-upcoming-issues?category=ipo")):
        try:
            rows = jget(cli, path)
        except Exception as e:  # noqa: BLE001
            print(f"{path}: not available ({type(e).__name__})")
            continue
        if not isinstance(rows, list):
            continue
        read[status] = True
        for r in rows:
            sym = r.get("symbol")
            if not sym or any(i["sym"] == sym for i in issues):
                continue
            it = {"sym": sym, "name": r.get("companyName"), "series": r.get("series"), "type": r.get("issueType"),
                  "open": date(r.get("issueStartDate")), "close": date(r.get("issueEndDate")), "band": band(r.get("issuePrice")),
                  "status": status}
            h = after_close(it, now)
            if status == "open":
                if not read_bids(cli, it, now) or "total" not in it["sub"]:
                    t = fnum(r.get("noOfTotalMeantcons")) if fnum(r.get("noOfTotalMeantcons")) is not None else fnum(r.get("noOfTime"))
                    if t is not None:
                        it.setdefault("sub", {})["total"] = round(t, 2)
                        it.setdefault("subAt", now.isoformat(timespec="minutes"))
                        it.setdefault("subSrc", "NSE")
                # NSE leaves an issue on its "current" list for an evening or two after the last day of bidding
                if h is not None and h >= FINAL:
                    it["status"] = "closed"
                    if "qib" in it.get("sub", {}) or "total" in it.get("sub", {}):
                        it["final"] = True
            issues.append(it)
            print(sym, it["status"], it.get("band"), it.get("sub"))
    if not read:
        # NSE blocks now and then; a missed run is fine. Only a long gap is a real problem worth an email.
        if stale(26):
            sys.exit("NSE gave nothing for over a day: check the NSE pages or the script")
        print("No issues read this time (NSE refused); keeping the previous file")
        return
    issues += carry(cli, old, {i["sym"] for i in issues}, read, now)
    # once a day: anything this job missed while GitHub skipped its runs
    past = last.get("past")
    if past != now.date().isoformat():
        more = missed(cli, {i["sym"] for i in issues}, now)
        if more is not None:
            issues += more
            past = now.date().isoformat()
    for it in issues:
        # the lot size is on the issue's page: read once and kept (0: a closed issue whose page has none)
        lot = (was.get(it["sym"]) or {}).get("lot", it.get("lot"))
        if lot is None:
            lot = lot_size(detail(cli, it)) or (0 if it["status"] == "closed" and DETAIL.get(it["sym"]) else None)
        if lot is not None:
            it["lot"] = lot
    anchors(cli, issues, now)
    issues.sort(key=lambda i: i.get("close") or "", reverse=True)
    issues.sort(key=lambda i: {"open": 0, "upcoming": 1}.get(i["status"], 2))
    if not issues:
        print("No open, upcoming or recently closed issue")
    json.dump({"checked": now.isoformat(timespec="minutes"), "source": "NSE public IPO pages", "past": past, "issues": issues},
              open(OUT, "w"), ensure_ascii=False, indent=0)


if __name__ == "__main__":
    main()
