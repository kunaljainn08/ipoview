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
from fetch_peer_data import Client, read_csv, weekdays_back, is_fund, fsafe, parse_date, file_day, DATA, FUND, IST  # noqa: E402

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
# NSE's pages drop the commas of its own industry names, and a dozen companies still carry its pre-2022 names
OFFICIAL = {n.replace(",", ""): n for n in (
    "Oil, Gas & Consumable Fuels", "Media, Entertainment & Publication", "Paper, Forest & Jute Products", "Gems, Jewellery And Watches",
    "Furniture, Home Furnishing", "Residential, Commercial Projects", "Tour, Travel Related Services", "Film Production, Distribution & Exhibition",
    "Depositories, Clearing Houses and Other Intermediaries", "Healthcare Research, Analytics & Technology", "Aluminium, Copper & Zinc Products",
    "Compressors, Pumps & Diesel Engines", "Agricultural, Commercial & Construction Vehicles", "Road Assets - Toll, Annuity, Hybrid-Annuity")}
OLD_NAMES = {"CHEMICALS - SPECIALITY": "Specialty Chemicals", "CONSUMER FOOD": "Packaged Foods", "SPINNING-COTTON/BLENDED": "Other Textile Products",
             "HOSPITAL": "Hospital", "Industrial Equipments": "Industrial Products", "AUTO ANCILLARIES": "Auto Components & Equipments",
             "RESIDENTIAL/COMMERCIAL/SEZ Project": "Residential, Commercial Projects", "HOTELS/RESORTS": "Hotels & Resorts", "TRADING": "Trading & Distributors"}


def tidy_names(lv, co):
    """Official spellings, with the companies under a pre-2022 name moved to today's one. Returns (levels, companies)."""
    def fix(n):
        n = OFFICIAL.get(n, n)
        return "Dealers - Commercial Vehicles, Tractors, Construction Vehicles" if n.startswith("Dealers") and "Tractors" in n else n
    new = [[fix(x) for x in l] for l in lv]
    now = {l[3]: l for l in new if l[3] not in OLD_NAMES and not l[0].isupper()}
    out, ix, mp = [], {}, {}
    for i, l in enumerate(new):
        l = now.get(OLD_NAMES.get(l[3], ""), l)
        k = tuple(l)
        if k not in ix:
            ix[k] = len(out)
            out.append(list(l))
        mp[i] = ix[k]
    return out, {s: [mp.get(e[0], -1)] + e[1:] for s, e in co.items()}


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
    return out, file_day(rows, d)


def market(cli, months=60):
    st = load("market.json", {})
    for d in weekdays_back(8):
        try:
            idx, day = index_file(cli, d)
        except Exception:  # noqa: BLE001
            continue
        if idx:
            st.update(date=day.isoformat(), idx=idx, source=f"{ARC}content/indices/ind_close_all_{d.strftime('%d%m%Y')}.csv")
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
                idx, _ = index_file(cli, d)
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
BSE_MAIN = ("A", "B", "T", "X", "XT")


def bse_new(series, code, isin):
    """A share BSE listed after April 2025: scrip codes run in order, and 5443xx was the last block before it."""
    return series in BSE_MAIN and code.isdigit() and 544370 <= int(code) < 700000 and isin.startswith("INE")


def bse_sme(cli, first_days=30):
    """BSE's daily price file lists only companies that traded that day, so each company's latest close is kept with its date.
    Kept too: companies newly listed on BSE's main board alone (NSE itself is one), the first day of every new listing ("first": day,
    open, close), older main-board companies that are not on NSE ("old", so that a peer like ASM Technologies has a price), and the day a price moved by more than the daily limit allows, which means a split or a bonus ("act")."""
    st = load("bse-sme.json", {"co": {}})
    co, main, first, act, older = (st.setdefault(k, {}) for k in ("co", "main", "first", "act", "old"))
    on_nse = {v.get("isin") for v in (load("prices.json", {}).get("prices") or {}).values()}
    have = st.get("date", "")
    days = 0
    for d in sorted(weekdays_back(first_days if not co else 6)):        # oldest first, so that a first day is the first day
        if have and d.isoformat() <= have:
            continue
        url = f"{BSE}download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{d.strftime('%Y%m%d')}_F_0000.CSV"
        try:
            blob = cli.get(url, referer=BSE, tries=1)
            if blob[:9].lstrip().lower().startswith(b"<!doctype"):
                continue
            rows = read_csv(blob.decode("utf-8", "replace"))
        except Exception as e:  # noqa: BLE001
            log(f"BSE price file {d}: not available ({type(e).__name__})")
            continue
        n, day = 0, file_day(rows, d).isoformat()
        for r in rows:
            ser, code, isin = r.get("SctySrs"), r.get("FinInstrmId") or "", r.get("ISIN", "")
            sme, c = ser in ("M", "MT", "MS"), fnum(r.get("ClsPric"))
            if r.get("FinInstrmTp") != "STK" or not c or not code or not (sme or code in main or ser in BSE_MAIN and isin.startswith("INE") and isin not in on_nse):
                continue
            box = co if sme or code in co else main if code in main or bse_new(ser, code, isin) else older
            old = box.get(code)
            if old and old[3] >= day:
                continue
            pc = fnum(r.get("PrvsClsgPric"))                                # 0 on the first day, so a missed file can't pass for one
            if not old and not pc and bse_new("B", code, isin):
                first[code] = [day, fnum(r.get("OpnPric")), c]
            if old and box is not older and pc and not 0.78 < c / pc < 1.28:
                act[code] = day
            box[code] = [re.sub(r"\s+", " ", r.get("FinInstrmNm", "")).strip(), isin, c, day, r.get("TckrSymb", "")]
            n += 1
        if n:
            days += 1
            st["date"] = max(st.get("date", ""), day)
        time.sleep(0.5)
    for code in [k for k, v in main.items() if v[1] in on_nse]:      # listed on both: NSE's file has it
        main.pop(code), first.pop(code, None), act.pop(code, None)
    for code in [k for k, v in older.items() if v[1] in on_nse]:
        older.pop(code)
    st["source"] = "BSE daily equity price file (groups M, MT and MS, and main-board companies that are not on NSE)"
    st["cols"] = ["name", "isin", "close", "date", "symbol"]
    save("bse-sme.json", st)
    log(f"BSE SME: {len(co)} companies with prices ({days} price files read); on BSE's main board alone: {len(main) + len(older)}")
    return st


# ---------------------------------------------------------------- one line per company
COLS = ["sym", "name", "board", "ind", "fy", "basis", "price", "pdate", "shares", "mcap", "rev", "revP", "ebitda", "ebit",
        "pat", "patT", "patP", "te", "nci", "borr", "cash", "cfo", "eps", "listed", "issue", "flags"]
F_FIN, F_PART, F_LATE, F_STALE, F_CHECK, F_EXCISE, F_ONCE, F_SHARES = 1, 2, 4, 8, 16, 32, 64, 128
FLAGS = {"1": "bank or finance company: EV and EBITDA don't apply", "2": "part-year figures only (listed after March)",
         "4": "new shares issued in a listing after the balance sheet date: net worth and cash leave out the IPO money",
         "8": "last traded more than 30 days before the price date", "16": "the filing's profit doesn't agree with its own EPS and share count",
         "32": "revenue shown net of excise duty",
         "64": "profit is mostly one-off gains, tax credits or a share of other companies' profit (or was cut by a large one-off charge): P/E, ROE and PAT margin left out",
         "128": "part of its paid-up shares are not in NSE's share count yet: multiples left out"}


def r2(v):
    if v is None:
        return None
    # small companies earn a crore or two: keep enough digits for their ratios
    v = round(v, 4 if abs(v) < 1 else 3 if abs(v) < 10 else 2 if abs(v) < 1000 else 1)
    return int(v) if v == int(v) else v


def fy_num(s):
    m = re.search(r"(\d\d)$", s or "")
    return int(m.group(1)) if m else 0


def latest(j):
    """The newest filed year of a company: consolidated when it is as recent as the standalone one. (years, basis)"""
    bs = (j or {}).get("bases") or {}
    c, st = bs.get("Consolidated") or [], bs.get("Standalone") or []
    return (c, "C") if c and (not st or c[0]["periodEnd"] >= st[0]["periodEnd"]) else (st, "S")


def split_shares(j, cap):
    """Shares in crore: NSE's own count. One exception, should NSE's file ever carry the new face value and price of a stock
    split with the old share count: the balance sheet's share capital doesn't change in a split, so it gives the count. The
    filing's separate "paid-up capital" line is never used for this: it is often mistyped (SKM Egg Products, FY26)."""
    sh, fv = cap["sh"] / 1e7, cap.get("fv")
    ys, _ = latest(j)
    x = ys[0]["x"] if ys else {}
    pc, ffv = x.get("scap"), x.get("fv")
    if pc and ffv and fv and ffv != fv and abs(sh * ffv / pc - 1) < 0.01:
        log(f"{cap['n']}: face value now ₹{fv:g} (₹{ffv:g} in its filing) but NSE's share count is the old one; {pc / fv:.4f} crore shares used")
        return pc / fv
    return sh


def company_row(sym, j, cap, ind, lv, day):
    """One company's comparison line, or None when it has no usable filing. Amounts in ₹ crore, shares in crore."""
    e = (ind.get(sym) or [-1, "", None, "", None, ""])
    fl = 0
    four = lv[e[0]] if 0 <= e[0] < len(lv) else None
    if four and four[1] == "Financial Services":
        fl |= F_FIN
    sh = split_shares(j, cap)
    if (dt.date.fromisoformat(day) - dt.date.fromisoformat(cap["d"])).days > 30:
        fl |= F_STALE
    base = [sym, None, 2 if cap["s"] == "BSE" else 1 if cap["s"] in SME else 0, e[0], "", "", cap["c"], cap["d"] if cap["d"] != day else "", round(sh, 4), r2(cap["c"] * sh)]
    tail = [e[1] or "", e[2]]
    blank = [None] * 13
    if not j:
        base[1] = cap["n"].title()
        return base + blank + tail + [fl]
    bs = j.get("bases") or {}
    c, st = bs.get("Consolidated") or [], bs.get("Standalone") or []
    ys, basis = latest(j)
    base[1] = j.get("name") or cap["n"].title()
    if not ys:
        return base + blank + tail + [fl]
    y = ys[0]
    x = y["x"]
    # results filed with NSE before the "listing date": it was already listed, and moved from the SME board to the main
    # board. That is no new listing and has no issue price
    first = min((d.isoformat() for d in (parse_date(str(p.get("filed") or "")[:11]) for b in (c, st) for p in b) if d), default="")
    if e[1] and first and first < e[1]:
        tail = ["", None]
    prev = next((p["x"] for p in ys[1:] if fy_num(p["fy"]) == fy_num(y["fy"]) - 1 and not p.get("months")), None)
    base[4], base[5] = y["fy"], basis
    part = bool(y.get("months") and y["months"] < 11)
    if part:
        fl |= F_PART
    if x.get("bank"):
        fl |= F_FIN
    rev, ed = x.get("rev"), x.get("ed")
    revp = x.get("revP") if x.get("revP") is not None else (prev or {}).get("rev")
    if rev and ed and 0 < ed < rev:
        rev -= ed
        edp = x.get("edP") if x.get("edP") is not None else (prev or {}).get("ed")
        revp = revp - edp if revp and edp and edp < revp else None
        fl |= F_EXCISE
    own = lambda d: None if not d else (d.get("pato") if d.get("pato") is not None else d.get("pat"))  # noqa: E731
    pat, patp = own(x), own(prev)
    te = x.get("teo") if x.get("teo") else x.get("te")
    # the share of subsidiaries that belongs to others: EBITDA counts all of a subsidiary, so EV must too
    nci = x["te"] - x["teo"] if x.get("teo") and x.get("te") and abs(x["te"] - x["teo"]) > 0.005 else None
    pb = x.get("pbe") if x.get("pbe") is not None else x.get("pbt")
    ebit = ebitda = None
    if not fl & F_FIN and pb is not None and x.get("fin") is not None and x.get("dep") is not None:
        ebitda = pb + x["fin"] + x["dep"] - (x.get("oi") or 0)
        ebit = ebitda - x["dep"]
    # sanity check on the filing itself: the profit must agree with its EPS × shares, by NSE's share count or the filing's own
    # (they differ after a bonus or split). A profit typed in the wrong unit, or of the wrong sign, fails both.
    # The market cap never uses the filing's share capital, which is often mistyped
    capv, fv, eps = x.get("scap") or x.get("cap"), x.get("fv"), x.get("eps")

    def agrees(p):
        t = [eps * sh / p] + ([eps * capv / fv / p] if capv and fv else [])
        return any(0.25 < v < 4 for v in t)
    # the owners' share of profit mistyped, the total right
    if eps and pat and x.get("pato") is not None and x.get("pat") and not agrees(pat) and agrees(x["pat"]):
        pat = x["pat"]
    # listed after the balance sheet with new shares since then: its cash, borrowings and net worth don't show the IPO money yet.
    # A move from the SME board to the main board, or an offer for sale only, adds no shares and changes nothing here
    if e[1] and e[1] > y["periodEnd"] and not (capv and fv and sh <= capv / fv * 1.02):
        fl |= F_LATE
    if pat and eps and not agrees(pat):
        fl |= F_CHECK
    # shares issued but not listed yet (preferential issues, conversions): NSE's count misses them, so the market cap is short.
    # The EPS shows which count is the real one: a balance sheet can also carry forfeited shares (JSW Steel), and those don't count
    if capv and fv and cap.get("fv") == fv and cap["s"] != "BSE" and 0.3 < sh * fv / capv < 0.9 and eps and pat:
        if abs(eps * capv / fv / pat - 1) < 0.1 < abs(eps * sh / pat - 1):
            fl |= F_SHARES
    # profit that didn't come from the business: a P/E on it means nothing
    pe0 = x.get("pbe")
    if not fl & F_FIN and pe0 is not None and pat is not None:
        if (pat > 0 and (pe0 <= 0 or pat > 1.25 * pe0)) or (pe0 > 0 and x.get("pbt") is not None and x["pbt"] < 0.6 * pe0):
            fl |= F_ONCE
    if rev is not None and rev < 0:
        fl |= F_CHECK
    # P/E is price ÷ reported EPS, as in an RHP, when the share count is still the year-end one and the EPS agrees with the
    # profit. After a bonus, split or new issue (EPS left blank here) it is market cap ÷ profit. The peer table does the same
    use_eps = bool(eps and pat and fv and any(k and abs(sh * fv / k - 1) <= 0.02 for k in (x.get("scap"), x.get("cap"))) and 0.8 < eps * sh / pat < 1.25)
    # profit including the share of other owners in subsidiaries, for the PAT margin (revenue counts all of a subsidiary)
    whole = x.get("pat") if x.get("pat") is not None and pat is not None and abs(x["pat"] - pat) > 0.0005 else None
    return base + [r2(rev), r2(revp), r2(ebitda), r2(ebit), r2(pat), r2(whole), r2(patp), r2(te), r2(nci), r2(x.get("borr")), r2(x.get("cash")),
                   r2(x.get("cfo")), eps if use_eps else None] + tail + [fl]


def bse_rows(ind, day):
    """BSE SME companies whose results were added by hand (data/manual.json): the share count is the filing's own paid-up
    capital ÷ face value, or "shares" in manual.json when new shares came later; "board": "main" for a main-board company; the price is BSE's. "basic" in manual.json, when given, is their basic industry."""
    man, bse = (load("manual.json", {}).get("companies") or {}), load("bse-sme.json", {})
    bse = {**(bse.get("co") or {}), **(bse.get("old") or {}), **(bse.get("main") or {})}
    names = {l[3]: i for i, l in enumerate(ind.get("lv") or [])}
    out = []
    for sym, m in sorted(man.items()):
        try:
            with open(os.path.join(FUND, fsafe(sym) + ".json"), encoding="utf-8") as f:
                j = json.load(f)
        except Exception:  # noqa: BLE001
            continue
        ys = (j.get("bases") or {}).get("Consolidated") or (j.get("bases") or {}).get("Standalone") or []
        x = ys[0]["x"] if ys else {}
        px = m.get("price") or {}
        live = next(((v[2], v[3]) for v in bse.values() if v[1] and v[1] == px.get("isin")), None)
        c, d = max([t for t in ((px.get("c"), px.get("d")), live) if t and t[0] and t[1]], key=lambda t: t[1], default=(None, None))
        if not c or not x.get("cap") or not x.get("fv"):
            continue
        e = [names.get(m.get("basic"), -1), "", None]
        r = company_row(sym, j, {"s": "EQ" if m.get("board") == "main" else "BSE", "n": j.get("name") or sym, "c": c, "sh": (m.get("shares") or x["cap"] / x["fv"]) * 1e7, "d": d}, {sym: e}, ind.get("lv") or [], day)
        r[1] = re.sub(r"\s*\(BSE SME\)\s*$", "", r[1])
        out.append(r)
    return out


def bench(day, caps, ind):
    lv, co = tidy_names(ind.get("lv") or [], ind.get("co") or {})
    ind = {"lv": lv, "co": co}
    fund = {}
    for p in glob.glob(os.path.join(FUND, "*.json")):
        if os.path.basename(p) == "index.json":
            continue
        try:
            with open(p, encoding="utf-8") as f:
                j = json.load(f)
            if j.get("mk") in ("sme", "equities"):
                fund[j["sym"]] = j
        except Exception:  # noqa: BLE001
            continue
    rows = []
    for sym, cap in sorted(caps.items()):
        # exchange-traded funds, rights entitlements and DVR shares (a second line of the same company) are not companies
        if is_fund(sym, cap["n"]) or re.search(r"-RE\d*$|DVR", sym):
            continue
        j = fund.get(sym)
        if not j and cap["s"] not in SME:
            continue
        rows.append(company_row(sym, j, cap, ind.get("co") or {}, ind.get("lv") or [], day))
    rows += bse_rows(ind, day)
    n = {"all": len(rows), "sme": sum(1 for r in rows if r[2] == 1), "smeFigures": sum(1 for r in rows if r[2] == 1 and r[14] is not None),
         "bseSmeFigures": sum(1 for r in rows if r[2] == 2 and r[14] is not None),
         "industry": sum(1 for r in rows if r[3] >= 0), "check": sum(1 for r in rows if r[-1] & F_CHECK),
         "oneOff": sum(1 for r in rows if r[-1] & F_ONCE)}
    out = {"date": day, "built": dt.datetime.now(IST).isoformat(timespec="minutes"),
           "source": "Market caps: NSE daily market-cap file. Figures: each company's latest full-year results filed with NSE (XBRL). Industry: NSE Indices classification.",
           "units": "₹ crore; shares in crore; price in ₹", "flags": FLAGS, "n": n, "lv": ind.get("lv") or [], "cols": COLS, "rows": rows}
    save("bench.json", out)
    log(f"Benchmark file: {n['all']} companies, {n['sme']} SME ({n['smeFigures']} with figures), {n['industry']} with an industry, {n['check']} set aside by the checks")
    return out


def main():
    cli = Client()
    day, caps = market_caps(cli)
    market(cli)
    bse_sme(cli)
    left = 0
    if caps:
        ind, left = industries(cli, caps, float(os.environ.get("INDUSTRY_BUDGET", "600")))
        bench(day, caps, ind)
    print("LEFT", left)


if __name__ == "__main__":
    main()
