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
    s,ct,b=get(url,ref="https://www.nseindia.com",acc="application/json");time.sleep(1.5)
    try:return json.loads(b)
    except Exception:print("not json",s,b[:200]);return []
def dump(sym,want_q):
    rows=jget(B+"integrated-filing-results?index=equities&symbol="+sym+"&period_ended=all&type=Integrated%20Filing-%20Financials")
    rows=rows if isinstance(rows,list) else rows.get("data",[])
    print("\n####",sym,len(rows),sorted(set((r.get("qe_Date"),r.get("consolidated")) for r in rows))[:12])
    m=[r for r in rows if str(r.get("qe_Date","")).upper()==want_q and r.get("consolidated")=="Standalone"] or [r for r in rows if str(r.get("qe_Date","")).upper()==want_q]
    if not m:return
    s2,ct,b=get(m[0]["xbrl"],ref="https://www.nseindia.com");t=b.decode("utf-8","replace");time.sleep(1.5)
    print("ROOT",re.findall(r'<!--[^>]*-->',t[:400]),len(t))
    for cid,body in re.findall(r'<xbrli:context id="([^"]+)">(.*?)</xbrli:context>',t,re.S)[:8]:
        print("  ctx",cid,re.findall(r'<xbrli:(startDate|endDate|instant)>([^<]+)<',body),"dim" if "Member" in body else "")
    for mm in re.finditer(r'<in-[\w-]+:(\w+)\b([^>]*)>([^<]{1,40})<',t):
        n,attrs,v=mm.groups();cr=re.search(r'contextRef="([^"]+)"',attrs)
        if cr and cr.group(1) in ("FourD","OneD","OneI","FiveD") and re.match(r'^-?[0-9.]+$|^[A-Za-z ]+$',v):print("  ",cr.group(1),n,v)
dump("KOTAKBANK","31-MAR-2026")
dump("KSB","31-DEC-2025")
import sys;sys.exit(0)
