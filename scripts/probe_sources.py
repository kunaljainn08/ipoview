#!/usr/bin/env python3
"""Diagnostics only: read a few companies with the current reader. Commits nothing."""
import os, sys, tempfile
sys.path.insert(0, os.path.dirname(__file__))
import fetch_peer_data as F
F.FUND = tempfile.mkdtemp()
cli = F.Client()
try:
    F.nse_session(cli)
except Exception as e:
    print("home", e)
for sym in ["SONA", "CRYSTALCP"]:
    st, out = F.update_company(cli, sym, {"n": sym, "i": ""})
    print("##", sym, st)
    for b, ys in (out.get("bases") or {}).items():
        for y in ys:
            x = y["x"]
            print("  ", b, y["fy"], y.get("months"), y["periodEnd"], {k: x.get(k) for k in ("rev", "ebitda", "pbt", "pat", "te", "borr")})
print("\n".join(F.LOG[-10:]))
