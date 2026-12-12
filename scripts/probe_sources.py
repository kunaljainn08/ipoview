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
show("NSE home","https://www.nseindia.com/",acc="text/html")
show("NSE results API","https://www.nseindia.com/api/corporates-financial-results?index=equities&symbol=BAJAJELEC&period=Annual",ref="https://www.nseindia.com",acc="application/json")
B="https://www.bseindia.com"
show("BSE header","https://api.bseindia.com/BseIndiaAPI/api/ComHeadernew/w?quotetype=EQ&scripcode=500031&seriesid=",ref=B,acc="application/json")
s,b=show("BSE announcements: Result","https://api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w?pageno=1&strCat=Result&strPrevDate=20260401&strScrip=500031&strSearch=P&strToDate=20261212&strType=C&subcategory=-1",ref=B,acc="application/json")
try:
    rows=json.loads(b).get("Table") or [];print("ROWS",len(rows))
    for r in rows[:10]:print("  ",{k:r.get(k) for k in ("NEWS_DT","HEADLINE","NEWSSUB","ATTACHMENTNAME","XML_NAME","CATEGORYNAME","SUBCATNAME","NSURL")})
    a=next((r.get("ATTACHMENTNAME") for r in rows if r.get("ATTACHMENTNAME")),None)
    if a:show("BSE attachment","https://www.bseindia.com/xml-data/corpfiling/AttachLive/"+a,ref=B)
except Exception as e:print("parse",e)
show("BSE results tab","https://api.bseindia.com/BseIndiaAPI/api/TabResults_PAR/w?scripcode=500031&tabtype=RESULTS",ref=B,acc="application/json")
