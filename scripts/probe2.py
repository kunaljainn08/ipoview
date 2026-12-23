import sys,os,json,re,time
sys.path.insert(0,os.path.dirname(os.path.abspath(__file__)))
from fetch_peer_data import Client,ET,_local
c=Client()
import urllib.parse
def show(url):
    b=c.get(url,referer="https://www.nseindia.com/",tries=2);r=ET.fromstring(b)
    ctx={}
    for x in r.iter():
        if _local(x.tag)=="context":
            s=e=None;dim=False
            for y in x.iter():
                n=_local(y.tag)
                if n=="startDate":s=y.text
                if n in("endDate","instant"):e=y.text
                if n in("explicitMember","typedMember"):dim=True
            if not dim: ctx[x.get("id")]=(s,e)
    print("CTX",ctx)
    for el in list(r):
        n=_local(el.tag)
        if el.get("contextRef") in ctx and n in("RevenueFromOperations","ProfitLossForPeriod","FinanceCosts","Equity","NameOfTheCompany","PaidUpValueOfEquityShareCapital","ProfitOrLossAttributableToOwnersOfParent","BorrowingsCurrent","BorrowingsNoncurrent","CashAndCashEquivalents"): print("  ",n,el.get("contextRef"),(el.text or "")[:40])
for s in sys.argv[1:]:
    print("=====",s)
    try: show(s)
    except Exception as e: print("ERR",e)
# listing entries of one SME: which periods and types exist
for sym in ["AJPACK","YOGIRAJ","SBTAPES"]:
    for u in ["integrated-filing-results?index=sme&symbol=%s&period_ended=all&type=Integrated%%20Filing-%%20Financials"%sym,"corporates-financial-results?index=sme&symbol=%s&period=Half-Yearly"%sym]:
        try:
            j=json.loads(c.get("https://www.nseindia.com/api/"+u,referer="https://www.nseindia.com",accept="application/json",tries=1));rows=j if isinstance(j,list) else j.get("data",[])
            print(sym,u[:28],len(rows),json.dumps(rows[:2])[:1200])
        except Exception as e: print(sym,"ERR",e)
        time.sleep(1)
