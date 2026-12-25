"""Temporary: corporate actions since April 2025, read again, against the first list."""
import sys,json,datetime as dt
sys.path.insert(0,'scripts')
import build_ipos as B
from fetch_peer_data import Client
J=json.load(open('data/ipos.json'));rows=[dict(zip(J['cols'],r)) for r in J['rows']]
cli=Client();B.session(cli);upto=dt.date(2026,12,24);days=B.Days(cli,upto)
ca={};ok=B.corporate_actions(cli,days,rows,ca,dt.date(2025,4,1),upto);print('CA ok',ok,json.dumps(ca,sort_keys=True));print('seed CA  ',json.dumps(J['ca'],sort_keys=True))
print({s:(B.fac(ca,s,'2026-12-24'),B.fac(J['ca'],s,'2026-12-24')) for s in set(ca)|set(J['ca'])})
f=B.filed_since(cli,dt.date(2026,12,1),dt.date(2026,12,26));print('filed in December',f and len(f),sorted(x for x in f if x in {r['sym'] for r in rows}) if f else None)
