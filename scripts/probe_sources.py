#!/usr/bin/env python3
"""Diagnostics only: shows which exchange results sources answer from GitHub's servers. Changes no files."""
import gzip, http.cookiejar, json, urllib.request, urllib.error, time
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
jar=http.cookiejar.CookieJar();op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
def get(url,ref=None,acc="*/*"):
    h={"User-Agent":UA,"Accept":acc,"Accept-Language":"en-US,en;q=0.9","Accept-Encoding":"gzip"}
    if ref:h["Referer"]=ref;h["Origin"]=ref.rstrip("/")
    try:
        with op.open(urllib.request.Request(url,headers=h),timeout=30) as r:
            b=r.read()
            if r.headers.get("Content-Encoding")=="gzip":b=gzip.decompress(b)
            return r.status,r.headers.get("Content-Type",""),b
    except urllib.error.HTTPError as e:return e.code,e.headers.get("Content-Type",""),e.read()[:300]
    except Exception as e:return None,type(e).__name__+": "+str(e)[:120],b""
def show(label,url,**k):
    s,ct,b=get(url,**k);print(f"\n### {label}\n{url}\nstatus={s} type={ct} bytes={len(b)}\n{b[:600].decode('utf-8','replace')}",flush=True);time.sleep(2);return s,b

import re
B="https://www.nseindia.com/api/"
def jget(url):
    s,ct,b=get(url,ref="https://www.nseindia.com",acc="application/json");time.sleep(2)
    try:return json.loads(b)
    except Exception:print("not json",s,b[:200]);return None
for sym in ("CROMPTON","EUREKAFORB"):
    j=jget(B+"integrated-filing-results?index=equities&symbol="+sym+"&period_ended=all&type=Integrated%20Filing-%20Financials")
    rows=j if isinstance(j,list) else (j or {}).get("data",[])
    print("\n####",sym,len(rows))
    for r in rows:print("  ",r.get("qe_Date"),r.get("consolidated"),r.get("audited"),r.get("type_Sub"),r.get("broadcast_Date"),r.get("xbrl"))
    m=[r for r in rows if str(r.get("qe_Date","")).upper()=="31-MAR-2026"]
    if sym=="CROMPTON" and m:
        print("FULL",json.dumps(m[0]))
        x=m[0].get("xbrl")
        s2,ct,b=get(x,ref="https://www.nseindia.com");print("XBRL",s2,ct,len(b))
        t=b.decode("utf-8","replace")
        print("ROOT",t[:600])
        ctx=re.findall(r'<xbrli:context id="([^"]+)">(.*?)</xbrli:context>',t,re.S)
        print("CONTEXTS",len(ctx))
        for cid,body in ctx[:40]:
            d=re.findall(r'<xbrli:(startDate|endDate|instant)>([^<]+)<',body);dim="dim" if "explicitMember" in body or "typedMember" in body else ""
            print("  ",cid,d,dim)
        for n in ("RevenueFromOperations","ProfitLossForPeriod","DilutedEarningsPerShareFromContinuingOperations","OtherEquity","PaidUpValueOfEquityShareCapital","FinanceCosts","NatureOfReportStandaloneConsolidated","ReportingQuarter","DateOfEndOfReportingPeriod","Borrowings","EquityAttributableToOwnersOfParent","Equity"):
            for mm in re.finditer(r'<([\w-]+):'+n+r'\b([^>]*)>([^<]*)<',t):print("  ",mm.group(1),n,re.search(r'contextRef="([^"]+)"',mm.group(2)).group(1),mm.group(3)[:60])
        names=sorted(set(re.findall(r'<in-[\w-]+:(\w+)',t)));print("ELEMENTS",len(names),names[:400])
import sys;sys.exit(0)
