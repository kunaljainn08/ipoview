"""Temporary: listing-day and daily prices of every share first traded since 1 Apr 2025, from NSE's and BSE's daily price files,
plus NSE's market-cap file and index closes on each listing date."""
import sys,io,csv,json,gzip,zipfile,datetime as dt,time,re,os
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,'scripts')
from fetch_peer_data import Client,read_csv
from build_bench import EQ,fnum,ARC,NSE
D0,S0=dt.date(2025,3,3),'2025-04-01'
days=[];d=D0
while d<=dt.date.today():
    if d.weekday()<6: days.append(d)   # Saturdays included: special sessions
    d+=dt.timedelta(1)
def nse(d):
    u=f"{ARC}content/cm/BhavCopy_NSE_CM_0_0_0_{d:%Y%m%d}_F_0000.csv.zip"
    try:
        z=zipfile.ZipFile(io.BytesIO(Client().get(u,referer=NSE,tries=2,timeout=40)));return d,read_csv(z.read(z.namelist()[0]).decode('utf-8','replace'))
    except Exception as e:return d,type(e).__name__+str(getattr(e,'code',''))
def bse(d):
    u=f"https://www.bseindia.com/download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{d:%Y%m%d}_F_0000.CSV"
    try:
        t=Client().get(u,referer='https://www.bseindia.com/',tries=2,timeout=40).decode('utf-8','replace')
        return d,read_csv(t) if 'ISIN' in t[:600] else 'nocsv'
    except Exception as e:return d,type(e).__name__+str(getattr(e,'code',''))
def scan(fn,ok,label):
    seen=set();new={};got=[];err={};shown=0
    for i in range(0,len(days),24):
        with ThreadPoolExecutor(3) as ex:R=list(ex.map(fn,days[i:i+24]))
        for d,rows in R:
            if isinstance(rows,str):err[d.isoformat()]=rows;continue
            got.append(d.isoformat())
            if not shown:print(label,list(rows[0].items()));shown=1
            fresh=[]
            for r in rows:
                isin=r.get('ISIN','');s=r.get('TckrSymb','');ser=r.get('SctySrs','')
                if not ok(ser,isin):continue
                k=s
                v=[d.isoformat()]+[fnum(r.get(x)) for x in('OpnPric','HghPric','LwPric','ClsPric','PrvsClsgPric','TtlTradgVol')]+[ser]
                if k in new:new[k]['d'].append(v);new[k]['isin2']=isin
                elif k not in seen and isin not in seen:
                    if d.isoformat()>=S0:new[k]={'isin':isin,'code':r.get('FinInstrmId'),'n':r.get('FinInstrmNm'),'d':[v]}
                fresh+=[k,isin]
            seen.update(fresh)
        time.sleep(.3)
    print(label,'days',len(got),'new',len(new),'errors on weekdays',{k:v for k,v in err.items() if dt.date.fromisoformat(k).weekday()<5});return new,got,seen
eqi=lambda isin:len(isin)==12 and isin.startswith('IN') and not isin.startswith('INF') and isin[7:9]=='01'
N,ng,nseen=scan(nse,lambda s,i:s in EQ and eqi(i),'NSE')
B,bg,bseen=scan(bse,lambda s,i:eqi(i),'BSE')
ld=sorted({v['d'][0][0] for v in N.values()})
def cap(ds):
    d=dt.date.fromisoformat(ds);out={}
    try:
        z=zipfile.ZipFile(io.BytesIO(Client().get(f"{ARC}archives/equities/bhavcopy/pr/PR{d:%d%m%y}.zip",referer=NSE,tries=3)))
        for r in read_csv(z.read(next(n for n in z.namelist() if re.search(r'mcap.*\.csv$',n,re.I))).decode('utf-8','replace')):
            c,sh=fnum(r.get('Close Price/Paid up value(Rs.)')),fnum(r.get('Issue Size'))
            if r.get('Series') in EQ and c and sh:out[r['Symbol']]=[r['Series'],c,sh,fnum(r.get('Face Value(Rs.)'))]
    except Exception as e:print('cap',ds,type(e).__name__,e)
    return ds,out
def idx(ds):
    d=dt.date.fromisoformat(ds);out={}
    try:
        for r in read_csv(Client().get(f"{ARC}content/indices/ind_close_all_{d:%d%m%Y}.csv",referer=NSE,tries=3).decode('utf-8','replace')):
            out[r['Index Name']]=fnum(r.get('Closing Index Value'))
    except Exception as e:print('idx',ds,type(e).__name__,e)
    return ds,{k:v for k,v in out.items() if k.upper() in('NIFTY 50','NIFTY 500','NIFTY SME EMERGE')}
with ThreadPoolExecutor(3) as ex:C=dict(ex.map(cap,ld+[ng[-1]]));I=dict(ex.map(idx,ld+[ng[-1]]))
print('listing dates',len(ld),'caps',sum(1 for v in C.values() if v),'idx',sum(1 for v in I.values() if v))
with gzip.open('perf/raw.json.gz','wt') as f:json.dump(dict(nse=N,bse=B,days=ng,bdays=bg,caps=C,idx=I),f,separators=(',',':'))
print(os.path.getsize('perf/raw.json.gz'))
