import sys,json
sys.path.insert(0,'scripts')
import fetch_peer_data as F
c=F.Client();F.fetch_sebi_rhps(c);J=json.load(open('data/rhps.json'));print(len(J['items']),'without pdf',[(i['date'],i['company'],i['page']) for i in J['items'] if not i['pdf']])
for i in J['items'][:12]:print(i['date'],i['company'],i['kind'],i['pdf'])
for i in [i for i in J['items'] if not i['pdf']][:2]:
    d=c.get(i['page'],referer=F.SEBI+'/',accept='text/html').decode('utf-8','replace');import re
    print(i['page'],len(d),re.findall(r'(?:iframe|embed|object|href|src)[^>]{0,250}attachdocs[^>]{0,200}',d)[:4],re.findall(r'<iframe[^>]+>',d)[:3])
print('prices since 24 Dec:',(F.fetch_prices(c,__import__('datetime').date(2026,12,24)) or {}).get('date'))
p=F.fetch_prices(c,__import__('datetime').date(2026,12,23));print('since 23 Dec:',p and (p['date'],p['source'],len(p['prices'])))
