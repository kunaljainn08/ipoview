import json,gzip,glob,os,statistics as st,datetime as dt
r=json.load(gzip.open('perf/raw.json.gz','rt'));N,B,caps,idx=r['nse'],r['bse'],r['caps'],r['idx']
I=json.load(open('data/industry.json'));ind,lv=I['co'],I['lv'];BP=json.load(open('perf/bse_issue.json'))
bi={v['isin']:v for v in B.values()}
KEEP=set()
EXTRA={'AEGISVOPAK','ARISINFRA','VIKRAN','SAATVIKGL','TATACAP','CANHLIFE','RSL','AMIRCHAND','LEAPIND','MOMSBELIEF','MONOMARK','APSISAERO','COREIN','DCCL'}
NOT={'SUDARSHAN','GSPLTRANS'}
ADJ={('N','AHCL'):[('2026-04-24',10)],('N','SHETHJI'):[('2026-12-14',2)],('N','CKKRETAIL'):[('2026-12-08',6)],('N','CORDELIA'):[('2026-08-25',10)],('N','AASTHA'):[('2026-09-28',2)],
 ('N','MPEL'):[('2026-08-31',38.7/((38.7+32)/3))],('B','APPL'):[('2026-05-12',2.5)],('B','MANOJJEWEL'):[('2026-08-21',37.14/((37.14+20)/2))]}
last=r['days'][-1];blast=r['bdays'][-1]
def pct(a,b):return round((a/b-1)*100,2) if a and b else None
# renamed symbols: carry on with the new symbol's close from NSE's market-cap files
for old,new in(('ARISINFRA','ARIS'),('AMIRCHAND','AEROPLANE')):
    e0=N[old]['d'][-1][0];N[old]['d']+=[[d,None,caps[d][new][1],None,caps[d][new][1],None,None,'EQ'] for d in sorted(caps) if d>e0 and new in caps[d]]
    ind[old]=ind[new][:2]+[None]+ind[new][3:];ALIAS=globals().setdefault('ALIAS',{});ALIAS[old]=new
B['DSM']['d'].append(['2026-12-24',None,None,None,35.95,None,None,'M'])
rows=[]
def add(ex,s,v,iss,board):
    d=v['d'];f=d[0];A=ADJ.get((ex,s),[])
    def fac(day):
        x=1
        for a,k in A:
            if day>=a:x*=k
        return x
    ser=[(q[0],q[4]*fac(q[0]),q[2]*fac(q[0]) if q[2] else None) for q in d if q[4]]
    L0=dt.date.fromisoformat(f[0])
    def at(days):
        t=(L0+dt.timedelta(days)).isoformat()
        if t>last:return None
        c=[q[1] for q in ser if q[0]<=t];return c[-1] if c else None
    e=ind.get(s) if ex=='N' else None
    rows.append(dict(ex=ex,sym=s,name=v['n'],isin=v['isin'],board=board,fy='FY26' if f[0]<'2026-04-01' else 'FY27',listed=f[0],issue=iss,open=f[1],close1=f[4],
      gOpen=pct(f[1],iss),gClose=pct(f[4],iss),m1=pct(at(30),iss),m3=pct(at(91),iss),m6=pct(at(182),iss),y1=pct(at(365),iss),
      price=d[-1][4],pdate=d[-1][0],adj=round(fac(d[-1][0]),3),ret=pct(ser[-1][1],iss),fromClose=pct(ser[-1][1],f[4]),high=pct(max(q[2] for q in ser if q[2]),iss),low=pct(min(q[1] for q in ser),iss),
      n50=pct(idx[last].get('Nifty 50'),idx.get(f[0],{}).get('Nifty 50')),n500=pct(idx[last].get('Nifty 500'),idx.get(f[0],{}).get('Nifty 500')),
      ind=lv[e[0]][3] if e and e[0]>=0 else '',indi=e[0] if e else -1,sector=lv[e[0]][1] if e and e[0]>=0 else ''))
for s,v in N.items():
    iss=(ind.get(s) or [0,'',None])[2];f=v['d'][0]
    if s in NOT:continue
    if iss and (ind[s][1]!=f[0]) and s not in KEEP:continue
    if iss or s in EXTRA:add('N',s,v,iss or f[5],'SME' if f[7] in('SM','ST','SZ') else 'Main')
for s,p in BP.items():add('B',s,B[s],p,'SME')
add('B','NSDL',B['NSDL'],800.0,'Main');add('B','NSE',B['NSE'],1785.0,'Main')
# ---- industry P/E on the listing day: NSE market caps of that day ÷ owners' profit of the last financial year ended before it
F={}
for p in glob.glob('data/fund/*.json'):
    if p.endswith('index.json'):continue
    j=json.load(open(p));o={}
    for b in('Standalone','Consolidated'):
        for e in j.get('bases',{}).get(b,[]):
            if e.get('part'):continue
            x=e['x'];pat=x.get('pato') if x.get('pato') is not None else x.get('pat')
            if x.get('pato') is not None and x.get('pat') and x.get('eps') and x.get('scap') and x.get('fv') and x['pato']:
                k=x['eps']*x['scap']/x['fv']
                if not .25<k/x['pato']<4 and .25<k/x['pat']<4:pat=x['pat']
            ok=pat is not None
            if ok and pat and x.get('eps') and (x.get('scap') or x.get('cap')) and x.get('fv') and not .25<x['eps']*(x.get('scap') or x['cap'])/x['fv']/pat<4:ok=False
            pb=x.get('pbe')
            once=pb is not None and pat is not None and pat>0 and (pb<=0 or pat>1.25*pb or (x.get('pbt') is not None and x['pbt']<.6*pb))
            if ok:o[e['fy']]=(pat,once,x.get('rev') or 0)
    F[j['sym']]=o
def fyof(day):return ('FY25','CY24') if day<'2026-04-01' else ('FY26','CY25')
def medpe(day,i,sme,me):
    C=caps.get(day) or {};k=fyof(day)
    def pes(lvl,brd):
        a=[]
        for s,c in C.items():
            e=ind.get(s)
            if s==me or not e or e[0]<0 or lv[e[0]][lvl]!=lv[i][lvl]:continue
            is_s=c[0] in('SM','ST','SZ')
            if brd is not None and is_s!=brd:continue
            p=next((F.get(s,{}).get(q) for q in k if F.get(s,{}).get(q)),None)
            if p and p[0]>0 and not p[1] and p[2]>=5:a.append(c[1]*c[2]/1e7/p[0])
        return a
    for lvl,brd in((3,sme),(3,None),(2,sme),(2,None),(1,sme),(1,None)):
        a=pes(lvl,brd)
        if len(a)>=8:return round(st.median(a),1),len(a),lv[i][lvl]+(' (SMEs)' if brd else ' (main board)' if brd is False else ' (all)')
    return None,0,''
for x in rows:
    x['shares']=None;x['ipe'],x['in'],x['ig']=None,0,''
    if x['ex']=='N':
        c=(caps.get(x['listed']) or {}).get(x['sym'])
        if c:x['shares']=round(c[2]/1e7,4)
        if x['indi']>=0:x['ipe'],x['in'],x['ig']=medpe(x['listed'],x['indi'],x['board']=='SME',x['sym'])
        x['mcapIssue']=round(x['shares']*x['issue'],2) if x['shares'] else None
        o=F.get(ALIAS.get(x['sym'],x['sym']),{});x['fundPat']=(o.get(fyof(x['listed'])[0]) or [None])[0]
json.dump(dict(last=last,rows=rows,idx=idx[last]),open('perf/rows.json','w'))
import collections
print(len(rows),collections.Counter((x['fy'],x['board'],x['ex']) for x in rows),last)
print('no ind',sum(1 for x in rows if x['ex']=='N' and not x['ipe']),'no shares',[x['sym'] for x in rows if x['ex']=='N' and not x['shares']][:20],'fundPat',sum(1 for x in rows if x.get('fundPat') is not None))
print('stale price',[(x['sym'],x['pdate']) for x in rows if x['pdate']<'2026-12-10'])
for f in('FY26','FY27'):
    for b in('Main','SME'):
        q=[x for x in rows if x['fy']==f and x['board']==b];g=lambda k:[x[k] for x in q if x[k] is not None]
        print(f,b,len(q),'open>issue',sum(v>0 for v in g('gOpen')),'at',sum(v==0 for v in g('gOpen')),'below',sum(v<0 for v in g('gOpen')),'med open',st.median(g('gOpen')),'med close',st.median(g('gClose')),'now med',st.median(g('ret')),'mean',round(st.mean(g('ret')),1),'above',sum(v>0 for v in g('ret')),'ipe',round(st.median(g('ipe')),1))
