import sys,os,json,io,re,time,subprocess
sys.path.insert(0,os.path.dirname(__file__))
from fetch_peer_data import Client,read_csv,UA
import urllib.request
def h(url,hd,n=500):
    req=urllib.request.Request(url,headers=hd)
    try:
        with urllib.request.urlopen(req,timeout=30) as r:
            b=r.read();print("OK",r.status,len(b),r.headers.get("Content-Type"),b[:n].decode("utf-8","replace"));return b
    except Exception as e:
        body=""
        try: body=e.read()[:300].decode("utf-8","replace")
        except Exception: pass
        print("FAIL",type(e).__name__,str(e)[:100],body.replace("\n"," ")[:300])
B="https://www.bseindia.com/";BA="https://api.bseindia.com/BseIndiaAPI/api/"
hd={"User-Agent":UA,"Accept":"application/json, text/plain, */*","Accept-Language":"en-US,en;q=0.9","Origin":"https://www.bseindia.com","Referer":B}
print("--- api with Origin");h(BA+"ComHeadernew/w?quotetype=EQ&scripcode=544023&seriesid=",hd)
print("--- honest UA");h(BA+"ComHeadernew/w?quotetype=EQ&scripcode=544023&seriesid=",{"User-Agent":"IPOView data job (github.com/kunaljainn08/ipoview)","Accept":"application/json","Referer":B,"Origin":"https://www.bseindia.com"})
print("--- list");h(BA+"ListofScripData/w?Group=&Scripcode=&industry=&segment=Equity&status=Active",hd,300)
print("--- home html");b=h(B,{"User-Agent":UA,"Accept":"text/html"},200)
if b:
    s=b.decode("utf-8","replace");js=re.findall(r'src="([^"]+\.js)"',s);print(js)
    seen=set()
    for j in js:
        u=j if j.startswith("http") else B+j.lstrip("/")
        try:
            t=urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":UA,"Referer":B}),timeout=40).read().decode("utf-8","replace")
        except Exception as e: print("js",u,e);continue
        print("js",u,len(t))
        for m in re.findall(r'[A-Za-z0-9_./-]*(?:api/)[A-Za-z0-9_]+/w[^"\'`]{0,80}',t): seen.add(m)
        for m in re.findall(r'["\'`]([A-Za-z0-9_/]*(?:XBRL|xbrl|Result|result|Integrat|SME|sme|Scrip)[A-Za-z0-9_/]*/w\?[^"\'`]{0,100})',t): seen.add("P:"+m)
        for m in re.findall(r'https://[a-z.]*bse[a-z]*\.com/[A-Za-z0-9_./-]*',t): seen.add("U:"+m)
    print(len(seen));print("\n".join(sorted(seen))[:12000])
print("--- bsesme");h("https://www.bsesme.com/",{"User-Agent":UA,"Accept":"text/html"},400)
for u in ["https://www.bseindia.com/downloads1/List_of_companies.csv","https://www.bseindia.com/corporates/List_Scrips.aspx","https://www.bseindia.com/data/xml/notices.xml","https://www.bseindia.com/robots.txt","https://api.bseindia.com/robots.txt"]:
    print("---",u);h(u,{"User-Agent":UA,"Referer":B},500)
print("--- gsec rbi")
for u in ["https://www.rbi.org.in/","https://website.rbi.org.in/web/rbi","https://www.fbil.org.in/","https://www.ccilindia.com/web/ccil/tenorwise-indicative-yields"]:
    print("---",u);b=h(u,{"User-Agent":UA,"Accept":"text/html"},100)
    if b:
        s=re.sub(r"\s+"," ",re.sub(r"<[^>]+>"," ",b.decode("utf-8","replace")))
        for m in re.finditer(r"(?:GS 20\d\d|G-?Sec|10 ?[Yy]ear)",s):
            print("   ",s[max(0,m.start()-60):m.end()+80]);
            if m.start()>0 and s.count("GS 20")>8: break
