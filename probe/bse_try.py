import json, os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts"))
import build_bench as K
st = K.bse_sme(K.Client())
json.dump(st, open("probe/bse-out.json", "w"), ensure_ascii=False, separators=(",", ":"))
print(st["date"], len(st["co"]), len(st["main"]), len(st["first"]), st["act"], st["main"])
