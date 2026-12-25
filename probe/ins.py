import sys,re
sys.path.insert(0,'scripts')
import build_ipos as B
from fetch_peer_data import Client,_local
import xml.etree.ElementTree as ET
c=Client();B.session(c)
for s in('CANHLIFE','NIVABUPA'):
    rows=B.filings_of(c,s,False);b,per=B.pick_periods(rows);print(s,b,[(p['end'].isoformat(),p['xbrl']) for p in per][:3])
    if not per:continue
    root=ET.fromstring(c.get(per[0]['xbrl'],referer=B.NSE));ctx={}
    for k in root.iter():
        if _local(k.tag)=='context':
            d=[(_local(e.tag),(e.text or '').strip()) for e in k.iter() if _local(e.tag) in('startDate','endDate','instant','explicitMember')];ctx[k.get('id')]=d
    print(len(ctx),{k:v for k,v in list(ctx.items())[:12]})
    seen={}
    for el in list(root):
        n=_local(el.tag);cr=el.get('contextRef')
        if cr and re.search('profit|premium|income|tax|surplus|revenue|expens',n,re.I) and len(str(el.text or ''))<24:seen.setdefault(n,[]).append((cr,(el.text or '').strip()))
    for n,v in list(seen.items())[:120]:print('  ',n,v[:3])
