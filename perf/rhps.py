"""Temporary: the pages of each new listing's RHP that carry the basis for the price and the issue summary, as text."""
import sys,io,json,gzip,zipfile,subprocess,tempfile,re,os,datetime as dt
from concurrent.futures import ThreadPoolExecutor
sys.path.insert(0,'scripts')
from fetch_peer_data import Client
rows=json.load(open('perf/rows.json'))['rows'];K=int(sys.argv[1]);syms=[r['sym'] for r in rows if r['ex']=='N'][K::4]
KEY=re.compile(r'basis\s+for\s+(?:the\s+)?(?:offer|issue)\s+price',re.I)
def one(s):
    e=[]
    for pat in(f'content/ipo/RHP_{s}.zip',f'content/ipo/PROS_{s}.zip',f'corporate/content/ipo/RHP_{s}.zip',f'content/ipo/RHP_{s}.pdf'):
        try:
            b=Client().get('https://nsearchives.nseindia.com/'+pat,referer='https://www.nseindia.com/',tries=2,timeout=90)
        except Exception as x:e.append(type(x).__name__+str(getattr(x,'code','')));continue
        try:
            if b[:2]==b'PK':
                z=zipfile.ZipFile(io.BytesIO(b));n=max((i for i in z.infolist() if i.filename.lower().endswith('.pdf')),key=lambda i:i.file_size);b=z.read(n)
            if b[:4]!=b'%PDF':e.append('notpdf');continue
            with tempfile.TemporaryDirectory() as t:
                open(t+'/a.pdf','wb').write(b);subprocess.run(['pdftotext','-layout',t+'/a.pdf',t+'/a.txt'],timeout=150)
                P=open(t+'/a.txt',encoding='utf-8',errors='replace').read().split('\f')
        except Exception as x:e.append('bad '+type(x).__name__);continue
        i0=next((i for i,p in enumerate(P) if i>20 and KEY.search('\n'.join([l for l in p.split('\n') if l.strip()][:6])) and len(re.findall(r'\.{8,}',p))<5),None)
        if i0 is None:i0=next((i for i,p in enumerate(P) if i>20 and re.search(r'P\s*/\s*E\)?\s+ratio',p,re.I)),None)
        keep=sorted(set(range(0,3))|(set(range(max(0,i0-1),min(len(P),i0+14))) if i0 is not None else set()))
        return s,{'u':pat,'n':len(P),'i0':i0,'p':{str(i+1):re.sub(r'[ ]{3,}','   ',P[i]) for i in keep if i<len(P)}}
    return s,{'e':e}
out={}
with ThreadPoolExecutor(3) as ex:
    for k,(s,v) in enumerate(ex.map(one,syms)):
        out[s]=v
        if 1:print(k,s,v.get('u'),v.get('n'),v.get('i0'),v.get('e'),flush=True)
print('found',sum('p' in v for v in out.values()),'of',len(out),'with section',sum(v.get('i0') is not None for v in out.values()));print({s:v['e'] for s,v in out.items() if 'e' in v})
json.dump(out,gzip.open(f'perf/rhp{K}.json.gz','wt'))
