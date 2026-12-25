import sys,json,re,time,urllib.parse,datetime as dt,zipfile,io
sys.path.insert(0,'scripts')
from fetch_peer_data import Client,_local,sebi_rows,SEBI
import xml.etree.ElementTree as ET
N='https://www.nseindia.com';c=Client()
def j(p,ref=N+'/',show=True):
    try:
        b=c.get(N+p,referer=ref,accept='application/json',tries=2);d=json.loads(b);
        if show:print('OK',p,len(b),type(d).__name__)
        return d
    except Exception as e:print('FAIL',p,type(e).__name__,getattr(e,'code',''));return None
try:c.get(N+'/',accept='text/html',tries=1)
except Exception as e:print('home',e)
IF='/api/integrated-filing-results?index=%s&symbol=%s&period_ended=all&type='+urllib.parse.quote('Integrated Filing- Financials')
for idx,s in(('equities','LGEINDIA'),('equities','TATACAP'),('equities','CARLINDIA'),('equities','LENSKART'),('sme','AAKAAR'),('equities','BAJAJHFL')):
    d=j(IF%(idx,s));rows=(d if isinstance(d,list) else (d or {}).get('data',[])) or []
    print('##',s,len(rows))
    for r in rows[:8]:print('  ',{k:(str(v)[:70]) for k,v in r.items() if v not in(None,'','-')})
    d2=j('/api/corporates-financial-results?index=%s&symbol=%s&period=%s'%(idx,s,'Half-Yearly' if idx=='sme' else 'Quarterly'));r2=(d2 if isinstance(d2,list) else (d2 or {}).get('data',[])) or []
    print('   old listing',len(r2),[{k:str(v)[:60] for k,v in r.items() if v not in(None,'','-')} for r in r2[:2]])
    x=next((v for r in rows for v in r.values() if isinstance(v,str) and v.lower().endswith('.xml')),None)
    if x:
        try:
            root=ET.fromstring(c.get(x,referer=N+'/',tries=2));ctx={}
            for q in root.iter():
                if _local(q.tag)=='context':
                    o={};
                    for e in q.iter():
                        n=_local(e.tag)
                        if n in('startDate','endDate','instant'):o[n]=(e.text or '').strip()
                        if n in('explicitMember','typedMember'):o['dim']=1
                    ctx[q.get('id')]=o
            print('  xbrl',x);print('  contexts',{k:v for k,v in ctx.items() if not v.get('dim')})
            for el in list(root):
                n=_local(el.tag)
                if el.get('contextRef') and not ctx.get(el.get('contextRef'),{}).get('dim') and re.search(r'^(RevenueFromOperations|Income|OtherIncome|ProfitBeforeTax|ProfitBeforeExceptional\w+|ExceptionalItems\w*|ProfitLossForPeriod|ProfitLossForThePeriod|FinanceCosts|DepreciationDep\w+|ProfitOrLossAttributableToOwnersOfParent|DateOfStart\w+|DateOfEnd\w+|Nature\w+|WhetherResults\w+|ReportingQuarter|DilutedEarningsLossPerShareFromContinuingAnd\w+)$',n):print('    ',n,el.get('contextRef'),(el.text or '')[:40])
        except Exception as e:print('  xbrl fail',type(e).__name__,e)
    time.sleep(1)
T=dt.date.today();F=lambda d:d.strftime('%d-%m-%Y')
for idx in('equities','sme'):
    d=j('/api/integrated-filing-results?index=%s&from_date=%s&to_date=%s&type=%s'%(idx,F(T-dt.timedelta(45)),F(T-dt.timedelta(38)),urllib.parse.quote('Integrated Filing- Financials')));rows=(d if isinstance(d,list) else (d or {}).get('data',[])) or [];print('market-wide',idx,len(rows),rows[:1])
    d=j('/api/corporates-corporateActions?index=%s&from_date=%s&to_date=%s'%(idx,F(T-dt.timedelta(30)),F(T+dt.timedelta(20))));rows=(d if isinstance(d,list) else (d or {}).get('data',[])) or [];print('corp actions',idx,len(rows),rows[:1]);print([ (r.get('symbol'),r.get('subject'),r.get('exDate')) for r in rows if re.search(r'split|bonus|sub-?division|consolid|rights',str(r.get('subject')),re.I)][:40])
d=j('/api/public-past-issues');rows=(d if isinstance(d,list) else (d or {}).get('data',[])) or [];print('past issues',len(rows));[print('  ',r) for r in rows[:6]]
for s in('CARLINDIA','SUPREET','HOTELPOLO'):
    d=j('/api/ipo-active-category?symbol='+s);print(json.dumps(d)[:1500])
    d=j('/api/ipo-detail?symbol=%s&series=EQ'%s);print([ (x.get('title'),str(x.get('value'))[:120]) for x in ((d or {}).get('issueInfo') or {}).get('dataList',[]) or []]);print({k:(str(v)[:200]) for k,v in (d or {}).items()} if d else None)
try:
    h=c.get(SEBI+'/sebiweb/home/HomeAction.do?doListing=yes&sid=3&ssid=15&smid=11',referer=SEBI+'/',accept='text/html').decode('utf-8','replace');R=sebi_rows(h);print('SEBI 15/11',len(h),len(R),[(r['date'],r['title'][:60]) for r in R[:8]])
    print(re.sub(r'\s+',' ',re.sub(r'<script.*?</script>|<style.*?</style>','',h,flags=re.S))[2000:5000])
    for sid,ssid,smid in((3,15,10),(3,15,11),(3,15,12),(3,16,0),(3,15,0)):
        h=c.get(SEBI+f'/sebiweb/home/HomeAction.do?doListing=yes&sid={sid}&ssid={ssid}&smid={smid}',referer=SEBI+'/',accept='text/html').decode('utf-8','replace');R=sebi_rows(h);t=re.search(r'<title>(.*?)</title>',h,re.S);print('SEBI',sid,ssid,smid,t and t.group(1).strip()[:90],len(R),[(r['date'],r['title'][:50]) for r in R[:5]]);time.sleep(1)
except Exception as e:print('SEBI fail',type(e).__name__,e)
