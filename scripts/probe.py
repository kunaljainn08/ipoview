import sys,os,json,io,zipfile,re,time,urllib.parse
sys.path.insert(0,os.path.dirname(__file__))
from fetch_peer_data import Client,read_csv
c=Client()
def t(label,url,ref,acc="*/*",n=600,raw=False):
    try:
        b=c.get(url,referer=ref,accept=acc,tries=1,timeout=30)
        s=b.decode("utf-8","replace")
        print(f"\n=== {label}: OK {len(b)} bytes\n{s[:n]}")
        return b
    except Exception as e:
        print(f"\n=== {label}: FAIL {type(e).__name__} {str(e)[:120]}")
N="https://www.nseindia.com/"; A="https://nsearchives.nseindia.com/"; B="https://www.bseindia.com/"; BA="https://api.bseindia.com/BseIndiaAPI/api/"
try: c.get(N,accept="text/html",tries=1); print("NSE home ok")
except Exception as e: print("NSE home",e)
b=t("PR zip",A+"archives/equities/bhavcopy/pr/PR221226.zip",N,n=0)
if b:
    z=zipfile.ZipFile(io.BytesIO(b))
    for i in z.infolist():
        print(i.filename,i.file_size)
        if re.search(r"mcap|sme|pe",i.filename,re.I):
            print("   ",z.read(i.filename).decode("utf-8","replace")[:700].replace("\n","\n    "))
t("PE file",A+"content/equities/peDetail/PE_221226.csv",N)
t("index close",A+"content/indices/ind_close_all_22122026.csv",N,n=9000)
t("SME list",A+"emerge/corporates/content/SME_EQUITY_L.csv",N)
t("EQUITY_L",A+"content/equities/EQUITY_L.csv",N,n=300)
J="application/json"
t("quote AAKAAR",N+"api/quote-equity?symbol=AAKAAR",N+"get-quotes/equity?symbol=AAKAAR",J,3000)
t("nextapi meta",N+"api/NextApi/apiClient/GetQuoteApi?functionName=getMetaData&symbol=AAKAAR",N,J,1500)
t("nextapi symboldata",N+"api/NextApi/apiClient/GetQuoteApi?functionName=getSymbolData&marketType=N&series=SM&symbol=AAKAAR",N,J,3000)
t("nextapi symboldata ST",N+"api/NextApi/apiClient/GetQuoteApi?functionName=getSymbolData&marketType=N&series=EQ&symbol=AARTIIND",N,J,3000)
b=t("BSE list",BA+"ListofScripData/w?Group=&Scripcode=&industry=&segment=Equity&status=Active",B,J,900)
if b:
    try:
        j=json.loads(b);print(len(j));import collections
        print(collections.Counter(x.get("GROUP") for x in j));print([x for x in j if x.get("GROUP") in("M","MT","MS")][:3])
    except Exception as e: print("x",e)
t("BSE header",BA+"ComHeadernew/w?quotetype=EQ&scripcode=544023&seriesid=",B,J,2000)
t("BSE results tab",BA+"TabResults_PAR/w?scripcode=544023&tabtype=RESULTS",B,J,2500)
t("BSE stocktrading",BA+"StockTrading/w?flag=&quotetype=EQ&scripcode=544023",B,J,900)
b=t("BSE bhav",B+"download/BhavCopy/Equity/BhavCopy_BSE_CM_0_0_0_20261222_F_0000.CSV",B,n=500)
if b:
    r=read_csv(b.decode("utf-8","replace"));import collections
    print(len(r),collections.Counter(x.get("SctySrs") for x in r))
t("BSE results page",B+"corporates/Comp_Resultsnew.aspx",B,"text/html",300)
t("BSE quote page",B+"stock-share-price/kalyani-cast-tech-ltd/kalyanicast/544023/",B,"text/html",1500)
