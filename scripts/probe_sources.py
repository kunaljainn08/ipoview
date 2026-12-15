#!/usr/bin/env python3
"""Diagnostics only: contexts inside a recently listed company's quarterly XBRL, and NSE's industry field. Commits nothing."""
import json, os, sys, urllib.parse, datetime as dt
sys.path.insert(0, os.path.dirname(__file__))
import fetch_peer_data as F
import xml.etree.ElementTree as ET
cli = F.Client()
try:
    F.nse_session(cli)
except Exception as e:
    print("home", e)
for sym in ["SONA", "CRYSTALCP"]:
    j = json.loads(cli.get("https://www.nseindia.com/api/integrated-filing-results?index=equities&symbol=" + sym + "&period_ended=all&type=" + urllib.parse.quote("Integrated Filing- Financials"), referer="https://www.nseindia.com", accept="application/json", tries=2))
    rows = j if isinstance(j, list) else j.get("data", [])
    for r in rows[:2]:
        blob = cli.get(r["xbrl"], referer="https://www.nseindia.com/", tries=2)
        root = ET.fromstring(blob)
        ctx = {}
        for c in root.iter():
            if F._local(c.tag) != "context": continue
            d = {}
            for e in c.iter():
                n = F._local(e.tag)
                if n in ("startDate", "endDate", "instant"): d[n] = (e.text or "").strip()
                if n in ("explicitMember", "typedMember"): d["dim"] = 1
            ctx[c.get("id")] = d
        revs = [(el.get("contextRef"), (el.text or "")[:14]) for el in root if F._local(el.tag) == "RevenueFromOperations"]
        print("##", sym, r.get("qe_Date"), r.get("consolidated"), "contexts:", {k: v for k, v in ctx.items() if not v.get("dim")})
        print("   revenue facts:", revs[:10])
        try:
            fig = F.parse_xbrl(blob); print("   parse ->", fig["fy"], fig["periodEnd"], {k: fig["x"].get(k) for k in ("rev", "pat")})
        except Exception as e:
            print("   parse ERR", e)
for sym in ["SONA", "MITSU", "KRONOX", "RELIANCE"]:
    try:
        j = json.loads(cli.get("https://www.nseindia.com/api/quote-equity?symbol=" + sym, referer="https://www.nseindia.com/get-quotes/equity?symbol=" + sym, accept="application/json", tries=2))
        print("## quote", sym, j.get("industryInfo"), (j.get("metadata") or {}).get("industry"), (j.get("info") or {}).get("companyName"), (j.get("securityInfo") or {}).get("issuedSize"))
    except Exception as e:
        print("## quote", sym, "ERR", type(e).__name__, str(e)[:80])
