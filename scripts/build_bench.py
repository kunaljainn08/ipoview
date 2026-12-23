#!/usr/bin/env python3
"""
IPOView benchmark data (runs on GitHub Actions after the peer data job; standard library only).

Everything comes from the exchanges' own files and pages, and RBI's home page:
  data/industry.json  NSE's four-level industry classification for every NSE company, main board and NSE Emerge (SME),
                      with its listing date and, for newer listings, its issue price. Asked for in turns, SMEs first.
  data/market.json    P/E, P/B and dividend yield of every NSE index (NIFTY SME EMERGE included), month-end history of
                      the main ones, and the 10-year government bond yield shown on RBI's home page.
  data/bse-sme.json   BSE SME companies with their latest close, from BSE's daily price file.
  data/bench.json     one line per company with the figures the dashboard compares: market cap, revenue, EBITDA, profit,
                      net worth, borrowings and cash, from the company's latest filed year (data/fund/).

Nothing is estimated. A figure that isn't in a filing stays blank.
"""
import datetime as dt, glob, io, json, os, re, sys, time, urllib.parse, zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from fetch_peer_data import Client, read_csv, weekdays_back, is_fund, fsafe, DATA, FUND, IST  # noqa: E402

NSE = "https://www.nseindia.com/"
ARC = "https://nsearchives.nseindia.com/"
BSE = "https://www.bseindia.com/"
EQ = ("EQ", "BE", "BZ", "SM", "ST", "SZ")
SME = ("SM", "ST", "SZ")
LOG = []


def log(m):
    print(m, flush=True)
    LOG.append(m)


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


def pdate(s):
    for f in ("%d %b %Y", "%d-%b-%Y", "%d-%m-%Y", "%Y-%m-%d"):
        try:
            return dt.datetime.strptime(str(s).strip()[:11].title(), f).date()
        except ValueError:
            pass
    return None


# ---------------------------------------------------------------- NSE: shares and market cap of every listed company
def market_caps(cli):
    """NSE's daily market-cap file (inside the PR zip): shares issued, close and last trading date of every company,
    including those that didn't trade that day (common for SMEs). Returns (date, {symbol: {...}})."""
    for d in weekdays_back(8):
        url = f"{ARC}archives/equities/bhavcopy/pr/PR{d.strftime('%d%m%y')}.zip"
        try:
            z = zipfile.ZipFile(io.BytesIO(cli.get(url, referer=NSE, tries=2)))
            name = next(n for n in z.namelist() if re.search(r"mcap.*\.csv$", n, re.I))
            rows = read_csv(z.read(name).decode("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001
            log(f"NSE market-cap file {d}: not available ({type(e).__name__})")
            continue
        out = {}
        for r in rows:
            sym, ser = r.get("Symbol"), r.get("Series")
            if ser not in EQ or not sym:
                continue
            c = fnum(r.get("Close Price/Paid up value(Rs.)"))
            sh = fnum(r.get("Issue Size"))
            if not c or not sh:
                continue
            ltd = pdate(r.get("Last Trade Date"))
            old = out.get(sym)
            if old and old["mc"] >= c * sh:
                continue
            out[sym] = {"s": ser, "n": re.sub(r"\s+", " ", r.get("Security Name", "")).strip(), "c": c, "sh": sh, "mc": c * sh,
                        "fv": fnum(r.get("Face Value(Rs.)")), "d": (ltd or d).isoformat(), "cat": (r.get("Category") or "").strip()}
        if out:
            log(f"NSE market caps {d}: {len(out)} companies ({sum(1 for v in out.values() if v['s'] in SME)} SME)")
            return d.isoformat(), out
    return None, {}


# ---------------------------------------------------------------- NSE: industry classification, listing date, issue price
def industries(cli, caps, budget):
    """Ask NSE for each company's classification, SMEs first, then companies with figures; each is asked again after 120 days."""
    st = load("industry.json", {})
    lv, co = st.get("lv") or [], st.get("co") or {}
    ix = {tuple(x): i for i, x in enumerate(lv)}
    fund = load(os.path.join("fund", "index.json"), {}).get("items", {})
    today = dt.datetime.now(IST).date()

    def due(sym):
        e = co.get(sym)
        if not e:
            return 0
        age = (today - (pdate(e[5]) or dt.date(2000, 1, 1))).days
        return age if age > (120 if e[0] >= 0 else 20) else None

    todo = []
    for sym, v in caps.items():
        if is_fund(sym, v["n"]) or re.search(r"-RE\d*$", sym):
            continue
        a = due(sym)
        if a is None:
            continue
        rank = 0 if v["s"] in SME else (1 if (fund.get(sym) or {}).get("f") else 2)
        todo.append((rank, -a, sym, v["s"]))
    todo.sort()
    t0, ok, bad, run = time.time(), 0, 0, 0
    for rank, _, sym, ser in todo:
        if time.time() - t0 > budget:
            break
        q = urllib.parse.quote(sym)
        try:
            j = json.loads(cli.get(f"{NSE}api/NextApi/apiClient/GetQuoteApi?functionName=getSymbolData&marketType=N&series={ser}&symbol={q}",
                                   referer=f"{NSE}get-quote/equity/{q}", accept="application/json", tries=1, timeout=25))
            r = (j.get("equityResponse") or [{}])[0]
            sec, tr = r.get("secInfo") or {}, r.get("tradeInfo") or {}
            four = [str(sec.get(k) or "").strip() for k in ("macro", "sector", "industryInfo", "basicIndustry")]
            i = -1
            if four[3] and four[3] != "-":
                k = tuple(four)
                if k not in ix:
                    ix[k] = len(lv)
                    lv.append(list(k))
                i = ix[k]
            ld = pdate(sec.get("listingDate"))
            co[sym] = [i, ld.isoformat() if ld else "", fnum(sec.get("issuedPrice")), sec.get("boardStatus") or "",
                       fnum(tr.get("marketLot")), today.isoformat()]
            ok += 1
            run = 0
        except Exception as e:  # noqa: BLE001
            bad += 1
            run += 1
            if run >= 8:
                log(f"NSE company pages stopped answering ({type(e).__name__}: {str(e)[:60]}); the rest next run")
                break
            time.sleep(2)
        time.sleep(0.35)
    for sym in [s for s in co if s not in caps]:  # delisted or renamed
        if (today - (pdate(co[sym][5]) or today)).days > 60:
            co.pop(sym)
    st = {"updated": dt.datetime.now(IST).isoformat(timespec="minutes"),
          "source": "NSE Indices industry classification, from each company's page on nseindia.com",
          "cols": ["classification", "listed", "issue price", "board", "lot", "checked"], "lv": lv, "co": co}
    save("industry.json", st)
    left = max(0, len(todo) - ok - bad)
    log(f"Industries: {ok} read this run, {bad} not reachable, {left} still to ask; {sum(1 for v in co.values() if v[0] >= 0)} companies classified")
    return st, left


# ---------------------------------------------------------------- index P/E, P/B; government bond yield
HIST = ["Nifty 50", "Nifty 500", "NIFTY SME EMERGE", "Nifty Smallcap 250", "Nifty Microcap 250", "Nifty Midcap 150", "Nifty Total Market"]


def index_file(cli, d):
    rows = read_csv(cli.get(f"{ARC}content/indices/ind_close_all_{d.strftime('%d%m%Y')}.csv", referer=NSE, tries=1).decode("utf-8", "replace"))
    out = {}
    for r in rows:
        pe, pb, dy = fnum(r.get("P/E")), fnum(r.get("P/B")), fnum(r.get("Div Yield"))
        if r.get("Index Name") and (pe or pb):
            out[r["Index Name"]] = [pe, pb, dy]
    return out


def market(cli, months=60):
    st = load("market.json", {})
    for d in weekdays_back(8):
        try:
            idx = index_file(cli, d)
        except Exception:  # noqa: BLE001
            continue
        if idx:
            st.update(date=d.isoformat(), idx=idx, source=f"{ARC}content/indices/ind_close_all_{d.strftime('%d%m%Y')}.csv")
            log(f"Index valuations {d}: {len(idx)} indices")
            break
    # month-end history of the main indices, once each
    hist = st.setdefault("hist", {})
    y, m = dt.datetime.now(IST).year, dt.datetime.now(IST).month
    got = 0
    for k in range(1, months + 1):
        mm = (y * 12 + m - 1) - k
        yy, mo = divmod(mm, 12)
        key = f"{yy}-{mo + 1:02d}"
        if key in hist:
            continue
        end = dt.date(yy + (mo == 11), (mo + 1) % 12 + 1, 1) - dt.timedelta(days=1)
        for back in range(7):
            d = end - dt.timedelta(days=back)
            if d.weekday() > 4:
                continue
            try:
                idx = index_file(cli, d)
            except Exception:  # noqa: BLE001
                time.sleep(0.3)
                continue
            low = {n.lower(): v for n, v in idx.items()}
            row = {n: low[n.lower()][:2] for n in HIST if n.lower() in low}
            if row:
                hist[key] = row
                got += 1
                break
            time.sleep(0.3)
    if got:
        log(f"Index history: {got} month-ends added ({len(hist)} in all)")
    try:
        s = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", cli.get("https://www.rbi.org.in/", accept="text/html", tries=2).decode("utf-8", "replace")))
        i = s.find("Government Securities Market")
        blk = s[i:i + 700] if i >= 0 else ""
        on = re.findall(r"as on ([A-Z][a-z]+ \d{1,2}, \d{4})", s[:i])
        bonds = [(int(b[1]), b[0], float(b[2])) for b in re.findall(r"((?:\d\.\d\d)% GS (20\d\d))\s*:\s*(\d{1,2}\.\d+)%", blk)]
        want = dt.datetime.now(IST).year + 10
        if bonds:
            b = min(bonds, key=lambda x: abs(x[0] - want))
            if abs(b[0] - want) <= 2 and 3 < b[2] < 15:
                st["gsec"] = {"name": b[1], "y": b[2], "date": on[-1] if on else "", "source": "https://www.rbi.org.in/"}
                log(f"Government bond: {b[1]} at {b[2]}% ({on[-1] if on else 'no date'})")
    except Exception as e:  # noqa: BLE001
        log(f"RBI home page not read ({type(e).__name__}); the earlier bond yield is kept")
    save("market.json", st)
    return st


# ---------------------------------------------------------------- BSE SME: names and closing prices
def bse_sme(cli, first_days=30):
    """BSE's daily price file lists only companies that traded that day, so each company's latest close is kept with its date."""
    st = load("bse-sme.json", {"co": {}})
    co = st.setdefault("co", {})
    have = st.get("date", "")
    days = 0
    for d in weekdays_back(first_days if not co else 6):
        if have and d.isoformat() <= have:
            break
        url = f"{BSE}download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{d.strftime('%Y%m%d')}_F_0000.CSV"
        try:
            blob = cli.get(url, referer=BSE, tries=1)
            if blob[:9].lstrip().lower().startswith(b"<!doctype"):
                continue
            rows = read_csv(blob.decode("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001
            log(f"BSE price file {d}: not available ({type(e).__name__})")
            continue
        n = 0
        for r in rows:
            if r.get("SctySrs") not in ("M", "MT", "MS") or r.get("FinInstrmTp") != "STK":
                continue
            c = fnum(r.get("ClsPric"))
            code = r.get("FinInstrmId")
            if not c or not code:
                continue
            old = co.get(code)
            if old and old[3] >= d.isoformat():
                continue
            co[code] = [re.sub(r"\s+", " ", r.get("FinInstrmNm", "")).strip(), r.get("ISIN", ""), c, d.isoformat(), r.get("TckrSymb", "")]
            n += 1
        if n:
            days += 1
            st["date"] = max(st.get("date", ""), d.isoformat())
        time.sleep(0.5)
    st["source"] = "BSE daily equity price file (groups M, MT and MS)"
    st["cols"] = ["name", "isin", "close", "date", "symbol"]
    save("bse-sme.json", st)
    log(f"BSE SME: {len(co)} companies with prices ({days} price files read)")
    return st


def main():
    cli = Client()
    day, caps = market_caps(cli)
    if caps:
        save("caps.json", {"date": day, "co": {s: [v["s"], v["n"], v["c"], v["sh"], v["d"], v["fv"], v["cat"]] for s, v in caps.items()}})
    market(cli)
    bse_sme(cli)
    left = 0
    if caps:
        _, left = industries(cli, caps, float(os.environ.get("INDUSTRY_BUDGET", "600")))
    print("LEFT", left)


if __name__ == "__main__":
    main()
