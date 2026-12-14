#!/usr/bin/env python3
"""Diagnostics only: reads a few NSE Emerge (SME) companies with the updated reader. Commits nothing."""
import json, os, sys, tempfile
sys.path.insert(0, os.path.dirname(__file__))
import fetch_peer_data as F
F.FUND = tempfile.mkdtemp()
cli = F.Client()
try:
    F.nse_session(cli)
except Exception as e:
    print("home page", e)
for sym in ["SHREEOSFM", "DHARIWAL", "KRISHCA", "ORIANA", "OBSCP", "KRONOX", "RELIANCE"]:
    st, out = F.update_company(cli, sym, {"n": sym, "i": ""})
    print("\n##", sym, st, out.get("mk") if isinstance(out, dict) else None)
    for b, ys in (out.get("bases") or {}).items():
        for y in ys:
            x = y["x"]
            print("  ", b, y["fy"], y["periodEnd"], y["filing"], {k: x.get(k) for k in ("rev", "ebitda", "pat", "nw", "debt", "mcap", "mat", "pur", "inv", "gm")})
print("\n".join(F.LOG[-30:]))
