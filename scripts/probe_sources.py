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
get("https://www.nseindia.com/",acc="text/html")
def jget(url,ref="https://www.nseindia.com"):
    s,ct,b=get(url,ref=ref,acc="application/json");time.sleep(1.5)
    try:return s,json.loads(b)
    except Exception:return s,b[:300]
def rows(j):return j if isinstance(j,list) else (j.get("data",[]) if isinstance(j,dict) else [])
for sym in ["SHREEOSFM","DHARIWAL","KRISHCA","ORIANA"]:
    for idx in ["equities","sme"]:
        s,j=jget(B+"integrated-filing-results?index="+idx+"&symbol="+sym+"&period_ended=all&type=Integrated%20Filing-%20Financials")
        r=rows(j);print(f"\n## {sym} integrated index={idx} status={s} n={len(r)}",[(x.get("qe_Date"),x.get("consolidated"),x.get("type"),bool(x.get("xbrl"))) for x in r][:8] if r else str(j)[:200])
        for per in ["Half-Yearly","Annual","Quarterly","Others"]:
            s,j=jget(B+"corporates-financial-results?index="+idx+"&symbol="+sym+"&period="+per)
            r=rows(j)
            if r or idx=="sme":print(f"## {sym} legacy index={idx} period={per} status={s} n={len(r)}",[(x.get("toDate"),x.get("fromDate"),x.get("consolidated"),x.get("period"),str(x.get("xbrl"))[-40:]) for x in r][:6] if r else str(j)[:150])
# BSE
BR="https://www.bseindia.com/"
get(BR,acc="text/html")
def bse(label,url):
    s,ct,b=get(url,ref=BR,acc="application/json");time.sleep(1.5)
    print(f"\n### BSE {label} status={s} type={ct} bytes={len(b)}\n{b[:700].decode('utf-8','replace')}")
    return b
bse("scrip list SME","https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w?Group=&Scripcode=&industry=&segment=SME&status=Active")
bse("scrip list Equity M group","https://api.bseindia.com/BseIndiaAPI/api/ListofScripData/w?Group=M&Scripcode=&industry=&segment=Equity&status=Active")
bse("results 544000","https://api.bseindia.com/BseIndiaAPI/api/ResultsDataNew/w?scripcode=544000")
bse("annual results list","https://api.bseindia.com/BseIndiaAPI/api/Corpforthresults/w?scripcode=544000")
bse("financial results xbrl list","https://api.bseindia.com/BseIndiaAPI/api/GetFinancialResults/w?scripcode=544000")
b=bse("bhavcopy today-ish","https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_20261211_F_0000.CSV")
try:
    t=b.decode("utf-8","replace").splitlines();hdr=t[0].split(",");print(hdr)
    gi=hdr.index("FinInstrmTp") if "FinInstrmTp" in hdr else None
    import collections
    for col in ["SctySrs","FinInstrmTp","Sgmt"]:
        if col in hdr:
            k=hdr.index(col);print(col,collections.Counter(l.split(",")[k] for l in t[1:]).most_common(15))
except Exception as e:print("bhav parse",e)
import sys;sys.exit(0)
