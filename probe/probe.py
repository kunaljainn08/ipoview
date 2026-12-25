import sys,json,re,time,urllib.parse,urllib.request,datetime as dt
sys.path.insert(0,'scripts')
from fetch_peer_data import Client,sebi_rows,SEBI,UA
N='https://www.nseindia.com';c=Client()
def j(p,ref=N+'/'):
    try:
        b=c.get(N+p,referer=ref,accept='application/json',tries=2);return json.loads(b),len(b)
    except Exception as e:print('FAIL',p,type(e).__name__,getattr(e,'code',''));return None,0
try:c.get(N+'/',accept='text/html',tries=1)
except Exception as e:print('home',e)
def post(nv,nx,dd,extra=None):
    d={"nextValue":nv,"next":nx,"search":"","fromDate":"","toDate":"","fromYear":"","toYear":"","deptId":"","sid":"3","ssid":"15","smid":"11","ssidhidden":"15","intmid":"-1","sText":"Public Issues","ssText":"Red Herring Documents filed with ROC","smText":"","doDirect":dd};d.update(extra or {})
    req=urllib.request.Request(SEBI+"/sebiweb/ajax/home/getnewslistinfo.jsp",data=urllib.parse.urlencode(d).encode(),headers={"User-Agent":UA,"Referer":SEBI+"/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=11","Content-Type":"application/x-www-form-urlencoded","X-Requested-With":"XMLHttpRequest"})
    h=urllib.request.urlopen(req,timeout=40).read().decode('utf-8','replace');return sebi_rows(h),h
for a in(('0','n','1'),('1','s','-1'),('0','s','-1'),('1','n','-1'),('0','n','-1'),('0','s','1'),('0','s','0'),('1','n','1')):
    try:R,h=post(*a);print('SEBI',a,len(h),len(R),[(r['date'],r['title'][:40]) for r in R[:3]],[(r['date']) for r in R[-1:]])
    except Exception as e:print('SEBI',a,type(e).__name__,e)
    time.sleep(1)
h=c.get(SEBI+'/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=11',referer=SEBI+'/',accept='text/html').decode('utf-8','replace')
print('scripts',re.findall(r'<script[^>]+src=["\']([^"\']+)',h)[:30]);print([x[:300] for x in re.findall(r'(getnewslistinfo[^;]{0,300})',h)][:5]);print([x[:500] for x in re.findall(r'(function\s+searchForm\w*[\s\S]{0,500})',h)][:3])
T=dt.date.today();F=lambda d:d.strftime('%d-%m-%Y');TY=urllib.parse.quote('Integrated Filing- Financials')
for idx in('equities','sme'):
    for q in(f'&from_date={F(T-dt.timedelta(45))}&to_date={F(T-dt.timedelta(38))}&size=1000&page=1',f'&from_date={F(T-dt.timedelta(7))}&to_date={F(T)}&size=1000&page=1'):
        d,n=j(f'/api/integrated-filing-results?index={idx}{q}&type={TY}');rows=(d if isinstance(d,list) else (d or {}).get('data',[])) or [];print('market-wide',idx,q[:60],n,len(rows),{k:v for k,v in (d or {}).items() if k!='data'} if isinstance(d,dict) else '')
d,n=j('/api/public-past-issues');W='MONOMARK COREIN MOMSBELIEF LEAPIND AMIRCHAND RSL APSISAERO CANHLIFE TATACAP SAATVIKGL VIKRAN ARISINFRA AEGISVOPAK DCCL CARLINDIA NSE SBCL LGEINDIA'.split()
for r in d:
    if r.get('symbol') in W:print({k:v for k,v in r.items() if v})
import collections
print(collections.Counter(r.get('securityType') for r in d));L=[r for r in d if str(r.get('listingDate')).upper()[-4:] in('2025','2026')];print(len(L),'listed 2025-26; no issue price',sum(r.get('issuePrice') in(None,'-','') for r in L),[r.get('symbol') for r in L if r.get('issuePrice') in(None,'-','')][:60]);print(collections.Counter(type(r.get('issuePrice')).__name__ for r in L),[ (r['symbol'],r['issuePrice']) for r in L[:20]])
json.dump(d,open('probe/past.json','w'))
