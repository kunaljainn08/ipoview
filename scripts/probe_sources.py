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

from collections import Counter
def summ(label,url):
    s,ct,b=get(url,ref="https://www.nseindia.com",acc="application/json")
    print(f"\n### {label}\n{url}\nstatus={s} bytes={len(b)}",flush=True)
    try:
        j=json.loads(b);rows=j if isinstance(j,list) else (j.get("data") or j)
        if isinstance(rows,dict):print("KEYS",list(rows)[:20]);print(json.dumps(rows)[:800]);return
        print("ENTRIES",len(rows))
        if rows:print("FIRST",json.dumps(rows[0])[:900])
        ds=Counter(str(r.get("toDate") or r.get("qe_Date") or r.get("period") or "") for r in rows if isinstance(r,dict))
        print("PERIODS",sorted(ds.items(),key=lambda x:x[0])[-40:])
    except Exception as e:print("parse",e,b[:400])
    time.sleep(2)
B="https://www.nseindia.com/api/"
for per in ("Quarterly","Annual"):
    summ("results "+per,B+"corporates-financial-results?index=equities&symbol=CROMPTON&period="+per)
    summ("results "+per+" dated",B+"corporates-financial-results?index=equities&symbol=CROMPTON&period="+per+"&from_date=01-01-2025&to_date=12-12-2026")
summ("integrated filing A",B+"integrated-filing-results?index=equities&symbol=CROMPTON&period_ended=all&type=Integrated%20Filing-%20Financials")
summ("integrated filing B",B+"integrated-filing-results?index=equities&symbol=CROMPTON")
summ("integrated filing C",B+"corporates-integrated-filing?index=equities&symbol=CROMPTON")
summ("integrated filing D",B+"integrated-filing-results?index=equities&type=Integrated%20Filing-%20Financials&from_date=01-05-2026&to_date=31-05-2026")
summ("Eureka search",B+"search/autocomplete?q=eureka%20forbes")
summ("Eureka results",B+"corporates-financial-results?index=equities&symbol=EUREKAFORB&period=Quarterly")
summ("Eureka quote",B+"quote-equity?symbol=EUREKAFORB")
import sys;sys.exit(0)
