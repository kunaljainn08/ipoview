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

import re,urllib.request,urllib.parse
UA="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"
def peek(label,url,ref="https://www.sebi.gov.in/",data=None):
    try:
        h={"User-Agent":UA,"Referer":ref,"Accept":"text/html,application/xhtml+xml,*/*"}
        if data:h.update({"Content-Type":"application/x-www-form-urlencoded","X-Requested-With":"XMLHttpRequest"})
        req=urllib.request.Request(url,data=data,headers=h)
        with urllib.request.urlopen(req,timeout=40) as r:b=r.read();s=r.status;ct=r.headers.get("Content-Type")
    except Exception as e:
        s=getattr(e,"code",type(e).__name__);b=b"";ct=""
    t=b.decode("utf-8","replace")
    print(f"\n### {label}\n{url}\nstatus={s} type={ct} bytes={len(b)}",flush=True)
    rows=re.findall(r"<tr[^>]*>(.*?)</tr>",t,re.S)
    for r in rows[:12]:
        cells=[re.sub(r"<[^>]+>","",c).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>",r,re.S)]
        hrefs=re.findall(r'href=["\']([^"\']+)',r)
        if cells:print("  ROW",cells[:3],hrefs[:1])
    return t
t=peek("listing","https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=11")
data=urllib.parse.urlencode({"nextValue":"1","next":"n","search":"","fromDate":"","toDate":"","fromYear":"","toYear":"","deptId":"","sid":"3","ssid":"15","smid":"11","ssidhidden":"15","intmid":"-1","sText":"Public Issues","ssText":"Red Herring Documents filed with ROC","smText":"","doDirect":"1"}).encode()
peek("ajax next page","https://www.sebi.gov.in/sebiweb/ajax/home/getnewslistinfo.jsp",data=data)
m=re.search(r'href=["\'](https://www\.sebi\.gov\.in/filings/public-issues/[^"\']+)',t)
if m:
    d=peek("detail",m.group(1))
    print("  pdf links:",re.findall(r'(?:src|href|file)=["\']?([^"\'\s>]+\.pdf[^"\'\s>]*)',d)[:5])
import sys;sys.exit(0)
