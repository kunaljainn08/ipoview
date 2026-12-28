import json,os,re,sys,subprocess,io,zipfile
sys.path.insert(0,'scripts')
import fetch_peer_data as F
c=F.Client()
def save(n,u,ref=None):
    try:
        b=c.get(u,referer=ref);print(n,len(b),b[:8],flush=True)
        if b[:2]==b'PK':
            z=zipfile.ZipFile(io.BytesIO(b));
            for m in z.namelist():
                print('  in zip',m,z.getinfo(m).file_size)
                if m.lower().endswith('.pdf'):open('probe/'+n+'_'+re.sub(r'\W+','_',m)[-40:]+'.pdf','wb').write(z.read(m))
        elif b[:4]==b'%PDF':open('probe/'+n+'.pdf','wb').write(b)
        else:print(b[:300])
    except Exception as e:print(n,type(e).__name__,e,flush=True)
B='https://www.bseindia.com/'
save('asm_results',B+'xml-data/corpfiling/AttachHis/922619a2-f60d-4896-acaa-ccea5d387e1b.pdf',B)
save('asm_results2',B+'xml-data/corpfiling/AttachHis/9e327741-f348-4fb6-91e6-7d171cfc6172.pdf',B)
save('asm_ar','https://asmltd.com/wp-content/uploads/2026/07/ASM-Technologies-Limited-Annual-Report-25-26_1.pdf')
try:
    F.nse_session(c)
except Exception as e:print('nse',e)
for u in ('https://www.nseindia.com/api/ipo-detail?symbol=CONCEPTIA&series=SME','https://www.nseindia.com/api/ipo-detail?symbol=CONCEPTIA'):
    try:
        t=c.get(u,referer='https://www.nseindia.com/market-data/all-upcoming-issues-ipo').decode();print(t[:200])
        L=sorted(set(re.findall(r'https?://[^"\s<>\\]+\.(?:zip|pdf)',t,re.I)));print(L)
        for i,x in enumerate(L):
            if re.search(r'RHP|prospectus',x,re.I):save(f'conc{i}',x)
        if L:break
    except Exception as e:print(type(e).__name__,e)
for d in F.weekdays_back(3):
    try:
        u=f"{B}download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_{d.strftime('%Y%m%d')}_F_0000.CSV";b=c.get(u,referer=B,tries=1)
        if b[:9].lstrip().lower().startswith(b'<!doctype'):continue
        open('probe/bse.csv','wb').write(b);print('bhav',d,len(b));break
    except Exception as e:print(d,e)
