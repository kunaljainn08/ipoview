"""Temporary: find every IPO since April 2025 from an empty list and compare with the first list."""
import sys,json,datetime as dt,os
sys.path.insert(0,'scripts')
import build_ipos as B
from fetch_peer_data import Client
J=json.load(open('data/ipos.json'));S={r[0]:dict(zip(J['cols'],r)) for r in J['rows']}
cli=Client();upto=dt.date(2026,12,24);days=B.Days(cli,upto);rows=[]
n=B.new_listings(cli,days,rows,dt.date(2025,3,20));print('found',n,'price files read',sum(1 for v in days.got.values() if v))
R={r['sym']:r for r in rows}
print('missed',[(s,S[s]['name'],S[s]['listed']) for s in S if s not in R]);print('extra',[(s,R[s]['name'],R[s]['listed'],R[s]['issue']) for s in R if s not in S])
for k in('listed','issue','open','close','board','name'):
    d=[(s,S[s][k],R[s][k]) for s in S if s in R and S[s][k]!=R[s][k]];print('differs in',k,len(d),d[:12])
ca={};ok=B.corporate_actions(cli,days,rows,ca,dt.date(2025,4,1),upto);print('CA ok',ok,json.dumps(ca));print('seed CA',json.dumps(J['ca']))
B.returns(days,rows,ca,1500)
for r in rows:
    pass
bad=[];tot=0
for s in S:
    if s not in R:continue
    for k in('m1','m3','m6','y1'):
        a,b=S[s][k],R[s][k]
        if (dt.date.fromisoformat(S[s]['listed'])+dt.timedelta(dict(m1=30,m3=91,m6=182,y1=365)[k])-upto).days<-60:continue
        tot+=1
        if a!=b:bad.append((s,k,a,b))
print('returns compared',tot,'different',len(bad),bad[:30])
json.dump({'rows':rows,'ca':ca},open('probe/found.json','w'))
