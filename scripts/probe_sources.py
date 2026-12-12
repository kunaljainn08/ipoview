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

def peek(label,url,ref="https://www.nseindia.com"):
    s,ct,b=get(url,ref=ref);time.sleep(2)
    t=b[:20000].decode("utf-8","replace")
    print(f"\n### {label}\n{url}\nstatus={s} type={ct} bytes={len(b)}");print(t[:700])
for u in ["https://niftyindices.com/IndexConstituent/ind_niftytotalmarket_list.csv",
          "https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv",
          "https://nsearchives.nseindia.com/content/indices/ind_nifty500list.csv",
          "https://nsearchives.nseindia.com/content/indices/ind_niftytotalmarket_list.csv",
          "https://nsearchives.nseindia.com/content/indices/ind_niftymicrocap250_list.csv",
          "https://www.nseindia.com/api/equity-stockIndices?index=NIFTY%20TOTAL%20MARKET",
          "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv",
          "https://nsearchives.nseindia.com/emerge/corporates/content/SME_EQUITY_L.csv"]:
    peek(u.split("/")[-1][:40],u)
import sys;sys.exit(0)
