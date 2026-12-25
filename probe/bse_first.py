"""Temporary: every BSE equity that first appears in the daily price file after 1 April 2025, with its first day and its closes."""
import sys, os, json, gzip, datetime as dt, time
sys.path.insert(0, "scripts")
from fetch_peer_data import Client, read_csv, file_day, log
from concurrent.futures import ThreadPoolExecutor
BSE = "https://www.bseindia.com/"
cli = Client()
days = []
d = dt.date(2025, 3, 24)
while d <= dt.date(2026, 12, 24):
    if d.weekday() < 5:
        days.append(d)
    d += dt.timedelta(days=1)
# a few special sessions on weekends are not needed: a first day is always a normal session
def get(d):
    url = f"{BSE}download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{d.strftime('%Y%m%d')}_F_0000.CSV"
    for k in range(3):
        try:
            b = cli.get(url, referer=BSE, tries=1)
            if b[:9].lstrip().lower().startswith(b"<!doctype") or b[:5].lower().startswith(b"<html"):
                return d, None
            return d, b
        except Exception as e:
            err = type(e).__name__ + " " + str(getattr(e, "code", ""))
            if "404" in err:
                return d, None
            time.sleep(1.5 * (k + 1))
    return d, err
seen, co, missing, cols = set(), {}, [], None
t0 = time.time()
with ThreadPoolExecutor(3) as ex:
    for d, b in ex.map(get, days):
        if b is None or isinstance(b, str):
            missing.append((d.isoformat(), b))
            continue
        try:
            rows = read_csv(b.decode("utf-8", "replace"))
        except Exception as e:
            missing.append((d.isoformat(), "parse " + type(e).__name__))
            continue
        if not rows:
            missing.append((d.isoformat(), "empty")); continue
        cols = cols or list(rows[0])
        day = file_day(rows, d).isoformat()
        base = d <= dt.date(2025, 4, 1)
        for r in rows:
            code = r.get("FinInstrmId", "")
            if r.get("FinInstrmTp") != "STK" or not code.isdigit():
                continue
            if base:
                seen.add(code); continue
            if code not in co:
                if code in seen or int(code) < 540000 or int(code) >= 700000:
                    continue
                co[code] = {"n": r.get("FinInstrmNm"), "isin": r.get("ISIN"), "sym": r.get("TckrSymb"), "ser": r.get("SctySrs"), "first": day,
                            "o": r.get("OpnPric"), "c": r.get("ClsPric"), "pc": r.get("PrvsClsgPric"), "h": r.get("HghPric"), "l": r.get("LwPric"), "q": r.get("TtlTradgVol"), "s": []}
            x = co[code]
            x["s"].append([day, r.get("ClsPric"), r.get("PrvsClsgPric"), r.get("SctySrs"), r.get("ISIN") if r.get("ISIN") != x["isin"] else ""])
print("columns", cols)
print("days", len(days), "missing", len(missing), missing[:60])
print("new codes", len(co), "seconds", round(time.time() - t0))
by = {}
for x in co.values():
    by[x["ser"]] = by.get(x["ser"], 0) + 1
print("series", by)
with gzip.open("probe/bse_first.json.gz", "wt") as f:
    json.dump(co, f, separators=(",", ":"))
for code, x in list(co.items())[:12]:
    print(code, {k: v for k, v in x.items() if k != "s"}, len(x["s"]))
