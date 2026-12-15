#!/usr/bin/env python3
"""Diagnostics only: why do some main-board companies return no year-end figures? Commits nothing."""
import json, os, sys, tempfile, urllib.parse
sys.path.insert(0, os.path.dirname(__file__))
import fetch_peer_data as F
F.FUND = tempfile.mkdtemp()
cli = F.Client()
try:
    F.nse_session(cli)
except Exception as e:
    print("home", e)
for sym in ["MITSU", "CRYSTALCP", "PARNAXLAB", "3BBLACKBIO", "KSE", "CGVAK", "ARCL", "SONA"]:
    q = urllib.parse.quote(sym)
    for idx in ("equities", "sme"):
        try:
            j = json.loads(cli.get("https://www.nseindia.com/api/integrated-filing-results?index=" + idx + "&symbol=" + q + "&period_ended=all&type=" + urllib.parse.quote("Integrated Filing- Financials"), referer="https://www.nseindia.com", accept="application/json", tries=2))
            rows = j if isinstance(j, list) else j.get("data", [])
            print(f"## {sym} integrated {idx}: {len(rows)}", [(r.get("qe_Date"), r.get("consolidated"), r.get("type"), (r.get("xbrl") or "")[-30:]) for r in rows][:6])
        except Exception as e:
            print(f"## {sym} integrated {idx}: ERR {type(e).__name__} {str(e)[:80]}")
        for per in ("Quarterly", "Annual", "Half-Yearly"):
            try:
                j = json.loads(cli.get("https://www.nseindia.com/api/corporates-financial-results?index=" + idx + "&symbol=" + q + "&period=" + per, referer="https://www.nseindia.com", accept="application/json", tries=2))
                rows = j if isinstance(j, list) else j.get("data", [])
                if rows:
                    print(f"   legacy {idx} {per}: {len(rows)}", [(r.get("toDate"), r.get("consolidated"), r.get("period"), str(r.get("xbrl"))[-30:]) for r in rows][:5])
            except Exception as e:
                print(f"   legacy {idx} {per}: ERR {type(e).__name__}")
    try:
        st, out = F.update_company(cli, sym, {"n": sym, "i": ""})
        print("   update_company ->", st, list((out.get("bases") or {}).keys()) if isinstance(out, dict) else out)
    except Exception as e:
        print("   update_company ERR", e)
print("\n".join(F.LOG[-40:]))
