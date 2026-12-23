import sys,os,json,re,time
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from fetch_peer_data import Client,ET,_local
c=Client()
def show(url,full=True):
    b=c.get(url,referer="https://www.nseindia.com/",tries=2);r=ET.fromstring(b)
    ctx={}
    for x in r.iter():
        if _local(x.tag)=="context":
            s=e=None;dim=[]
            for y in x.iter():
                n=_local(y.tag)
                if n=="startDate":s=y.text
                if n in("endDate","instant"):e=y.text
                if n in("explicitMember","typedMember"):dim.append((y.text or "").strip()[:40])
            ctx[x.get("id")]=(s,e,dim)
    print("CTX",{k:v for k,v in ctx.items() if not v[2]})
    for el in list(r):
        n=_local(el.tag);cr=el.get("contextRef")
        if cr in ctx and (full or not ctx[cr][2]): print("  ",n,cr,"DIM" if ctx[cr][2] else "",(el.text or "").strip()[:60])
for i,s in enumerate(sys.argv[1:]):
    print("=====",s)
    try: show(s,False)
    except Exception as e: print("ERR",e)
