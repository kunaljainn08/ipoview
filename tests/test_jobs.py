#!/usr/bin/env python3
"""The data jobs, tested without the internet: python3 tests/test_jobs.py (standard library only).
Each case is something NSE or SEBI has really served, or a mistake an earlier version made."""
import datetime as dt, io, json, os, sys, unittest, zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
sys.dont_write_bytecode = True
import build_bench as K, build_ipos as B, fetch_ipo_live as L, fetch_peer_data as F  # noqa: E402

DAY = dt.date.fromisoformat


class Web:
    """Stands in for the web: answers from a list of (part of the address, body or exception)."""

    def __init__(self, *pages):
        self.pages, self.asked = list(pages), []

    def get(self, url, **kw):
        self.asked.append(url)
        for part, body in self.pages:
            if part in url:
                if isinstance(body, Exception):
                    raise body
                return body if isinstance(body, bytes) else json.dumps(body).encode()
        raise OSError("404 " + url)


def price_file(day, *rows):
    """NSE's daily price file: rows of (symbol, series, open, close, previous close, ISIN, name)."""
    t = "TradDt,TckrSymb,SctySrs,OpnPric,ClsPric,PrvsClsgPric,ISIN,FinInstrmNm\n" + "".join(
        f"{day},{s},{ser},{o},{c},{pc},{isin},{n}\n" for s, ser, o, c, pc, isin, n in rows)
    b = io.BytesIO()
    with zipfile.ZipFile(b, "w") as z:
        z.writestr("bhav.csv", t)
    return b.getvalue()


class Prices(unittest.TestCase):
    def test_holiday_file_keeps_its_own_date(self):
        # 25 Dec 2026: the address of a holiday served the prices of the day before
        csv = b"SYMBOL, SERIES, DATE1, CLOSE_PRICE\nAAA, EQ, 24-Dec-2026, 10.5\n"
        web = Web(("sec_bhavdata_full", csv))
        got = F.fetch_prices(web, None)
        self.assertEqual((got["date"], got["prices"]["AAA"]["c"]), ("2026-12-24", 10.5))
        self.assertIsNone(F.fetch_prices(Web(("sec_bhavdata_full", csv)), DAY("2026-12-24")))


class CorporateActions(unittest.TestCase):
    def test_factors(self):
        for text, want in (("Bonus 1:1", 2), ("BONUS 5:1", 6), ("Bonus 1:2/ Interim Dividend - Rs 2 Per Share", 1.5),
                           ("Face Value Split (Sub-Division) - From Rs 10/- Per Share To Re 1/- Per Share", 10),
                           ("Consolidation Of Shares From Re 1/- To Rs 10/-", 0.1), ("Interim Dividend - Rs 5 Per Share", 1), ("Demerger", 1)):
            self.assertAlmostEqual(B.factor(text), want, msg=text)
        # MPEL, 31 Aug 2026: two rights shares at ₹16 for each one held, last price ₹38.70
        self.assertAlmostEqual(B.factor("RIGHTS 2:1 @ PREMIUM RS 6/-", 38.7, 10), 38.7 / ((38.7 + 32) / 3))

    def test_bonus_and_split_on_one_day_both_count(self):
        rows = [{"sym": "AHCL", "listed": "2025-07-01"}]
        acts = [{"symbol": "AHCL", "subject": "Bonus 1:1", "exDate": "24-Apr-2026"}, {"symbol": "AHCL", "exDate": "24-Apr-2026",
                 "subject": "Face Value Split (Sub-Division) - From Rs 10/- Per Share To Rs 2/- Per Share"}, {"symbol": "AHCL", "subject": "Bonus 1:1", "exDate": "24-Apr-2026"}]
        web, ca = Web(("corporateActions", acts)), {}
        B.corporate_actions(web, B.Days(web, DAY("2026-04-30")), rows, ca, DAY("2026-04-20"), DAY("2026-04-30"))
        B.corporate_actions(web, B.Days(web, DAY("2026-04-30")), rows, ca, DAY("2026-04-20"), DAY("2026-04-30"))
        self.assertEqual(B.fac(ca, "AHCL", "2026-04-24"), 10)
        self.assertEqual(B.fac(ca, "AHCL", "2026-04-23"), 1)


class Listings(unittest.TestCase):
    PAST = [
        {"symbol": "LEAP", "company": "Leap India Limited", "securityType": "Equity", "ipoStartDate": "07-AUG-2026", "ipoEndDate": "11-AUG-2026", "listingDate": "14-AUG-2026", "priceRange": "Rs.151 to Rs.159", "issuePrice": "   159"},
        {"symbol": "RAYS", "company": "Rays of Belief Limited- For Profit Social Enterprise (FPSE)", "securityType": "Equity", "ipoStartDate": "07-AUG-2026", "ipoEndDate": "11-AUG-2026", "listingDate": "-", "priceRange": "Rs.227 to Rs.239", "issuePrice": "-"},
        {"symbol": "ESFL", "company": "Essen Speciality Films Limited", "securityType": "SME", "ipoStartDate": "23-JUN-2023", "ipoEndDate": "27-JUN-2023", "listingDate": "14-AUG-2026", "priceRange": "Rs.101 to Rs.107", "issuePrice": "115"},
        {"symbol": "129DCCL28A", "company": "Dar Credit & Capital Limited", "securityType": "DEBT", "ipoStartDate": "07-AUG-2026", "ipoEndDate": "11-AUG-2026", "listingDate": "14-AUG-2026", "priceRange": "-", "issuePrice": "100000"},
        {"symbol": "OLDCO", "company": "Old Company Limited", "securityType": "Equity", "ipoStartDate": "07-AUG-2026", "ipoEndDate": "11-AUG-2026", "listingDate": "14-AUG-2026", "priceRange": "Rs.10 to Rs.11", "issuePrice": "11"}]
    D13 = price_file("2026-08-13", ("OLDCO", "EQ", 12, 12, 12, "INE0OLD01011", "OLD COMPANY LIMITED"))
    D14 = price_file("2026-08-14", ("LEAPIND", "EQ", 165.9, 144.93, 159, "INE00GO01025", "LEAP INDIA LIMITED"), ("RAYS", "BE", 239, 228.34, 239, "INE1FCO01014", "RAYS OF BELIEF LIMITED"),
                     ("OLDCO", "EQ", 11.2, 11.4, 12, "INE0OLD01011", "OLD COMPANY LIMITED"), ("ESFL", "EQ", 118, 120, 115, "INE0ESF01011", "ESSEN SPECIALITY FILMS"))

    def test_only_real_ipos_are_added(self):
        web = Web(("past-issues", self.PAST), ("20260813", self.D13), ("20260814", self.D14))
        rows = []
        B.new_listings(web, B.Days(web, DAY("2026-08-14")), rows, DAY("2026-07-01"))
        got = {r["sym"]: (r["name"], r["issue"], r["open"], r["close"], r["listed"]) for r in rows}
        # found under its trading symbol; found without a listing date, its price from the exchange's file; not a rights issue, a debenture,
        # a move between boards or a follow-on offer
        self.assertEqual(got, {"LEAPIND": ("Leap India Limited", 159, 165.9, 144.93, "2026-08-14"), "RAYS": ("Rays of Belief Limited", 239, 239, 228.34, "2026-08-14")})

    def test_return_after_a_month_uses_the_last_trade_and_the_split(self):
        web = Web(("20260911", price_file("2026-09-11", ("LEAPIND", "EQ", 16, 17, 16, "X", "LEAP"))))
        rows = [dict.fromkeys(B.COLS) | {"sym": "LEAPIND", "listed": "2026-08-14", "issue": 159}]
        B.returns(B.Days(web, DAY("2026-09-15")), rows, {"LEAPIND": [["2026-09-01", 10, "S"]]}, 60)
        self.assertEqual((rows[0]["m1"], rows[0]["m3"]), (round((170 / 159 - 1) * 100, 2), None))


def filing(*facts, dim=""):
    q = '<context id="OneD"><period><startDate>2026-07-01</startDate><endDate>2026-09-30</endDate></period></context>'
    y = '<context id="FourD"><period><startDate>2026-04-01</startDate><endDate>2026-09-30</endDate></period></context>'
    return ("<xbrl>" + q + y + dim + "".join(f'<{n} contextRef="{c}">{v}</{n}>' for n, c, v in facts) + "</xbrl>").encode()


class Results(unittest.TestCase):
    END = dt.date(2026, 9, 30)

    def test_the_quarter_not_the_year_to_date(self):
        # LG Electronics India, September 2026
        x = B.parse_period(filing(("RevenueFromOperations", "FourD", 146133950000), ("RevenueFromOperations", "OneD", 73800450000), ("OtherIncome", "OneD", 855550000),
                                  ("FinanceCosts", "OneD", 90330000), ("DepreciationDepletionAndAmortisationExpense", "OneD", 1227190000), ("ProfitBeforeExceptionalItemsAndTax", "OneD", 6546680000),
                                  ("ProfitBeforeTax", "FourD", 15327400000), ("ProfitBeforeTax", "OneD", 6546680000), ("ProfitLossForPeriod", "OneD", 4893480000)), self.END)
        self.assertEqual(x, {"m": 3, "rev": 7380.05, "ebitda": 700.87, "pbt": 654.67, "pbe": 654.67, "pat": 489.35, "oi": 85.56})

    def test_revenue_net_of_excise(self):
        dim = '<context id="E1"><period><startDate>2026-07-01</startDate><endDate>2026-09-30</endDate></period><scenario><explicitMember>x</explicitMember></scenario></context>'
        x = B.parse_period(filing(("RevenueFromOperations", "OneD", 2e10), ("ProfitBeforeTax", "OneD", 1e9), ("DescriptionOfOtherExpenses", "E1", "Excise duty"), ("OtherExpenses", "E1", 1.1e10), dim=dim), self.END)
        self.assertEqual(x["rev"], 900)

    def test_insurer(self):
        x = B.parse_period(filing(("NetPremiumIncome", "OneD", 25531600000), ("ProfitLossBeforeTax", "OneD", 482100000), ("ProfitLossAfterTaxAndExtraordinaryItems", "OneD", 430500000)), self.END)
        self.assertEqual((x["rev"], x["pbt"], x["pat"], x["ebitda"]), (2553.16, 48.21, 43.05, None))

    def test_newest_filing_and_basis(self):
        e = lambda b, d, w, n: {"consolidated": b, "qe_Date": d, "broadcast_Date": w, "xbrl": f"https://x/{n}.xml", "type": "Integrated Filing- Financials"}  # noqa: E731
        b, p = B.pick_periods([e("Standalone", "30-SEP-2026", "05-Nov-2026 10:00:00", "s"), e("Consolidated", "30-SEP-2026", "05-Nov-2026 10:00:00", "c1"),
                               e("Consolidated", "30-SEP-2026", "09-Nov-2026 10:00:00", "c2"), e("Consolidated", "30-JUN-2026", "05-Aug-2026 10:00:00", "c0")])
        self.assertEqual((b, [x["xbrl"][-6:] for x in p]), ("C", ["c2.xml", "c0.xml"]))


class BsePrices(unittest.TestCase):
    HEAD = "TradDt,FinInstrmTp,FinInstrmId,ISIN,TckrSymb,SctySrs,FinInstrmNm,OpnPric,ClsPric,PrvsClsgPric\n"

    def test_new_listings_splits_and_shares_on_nse_too(self):
        import tempfile
        keep, days = K.DATA, K.weekdays_back
        K.DATA = tempfile.mkdtemp()
        try:
            K.save("prices.json", {"prices": {"CARLINDIA": {"c": 504, "isin": "INE0CAR01011"}}})
            K.save("bse-sme.json", {"co": {"534708": ["SHANTI GURU INDUSTRIES LIMITED", "INE892L01019", 8.7, "2026-09-22", "SHANTIGURU"]}, "date": "2026-09-23"})
            K.weekdays_back = lambda n=10: [DAY("2026-09-25"), DAY("2026-09-24"), DAY("2026-09-23")]
            web = Web(("20260924", (self.HEAD + "2026-09-24,STK,544937,INE721I01024,NSE,A,National Stock Exchange of Ind,1800,1818,0\n"
                                    "2026-09-24,STK,544938,INE0CAR01011,CARLINDIA,B,Carlsberg India Limited,509,504,0\n"
                                    "2026-09-24,STK,526433,INE867C01010,ASMTEC,B,ASM TECHNOLOGIES LTD.,6900,6879.45,6889.05\n"
                                    "2026-09-24,STK,545072,INE2WC201013,PAPTECH,MT,Paptech Corp Limited,100.08,100.57,0\n"
                                    "2026-09-24,STK,534708,INE892L01019,SHANTIGURU,MT,SHANTI GURU INDUSTRIES LIMITED,9,9,8.7\n").encode()),
                      ("20260925", (self.HEAD + "2026-09-25,STK,544937,INE721I01024,NSE,A,National Stock Exchange of Ind,1830,1850,1818\n"
                                    "2026-09-25,STK,545072,INE2WC201013,PAPTECH,MT,Paptech Corp Limited,50,50.5,100.57\n").encode()))
            K.bse_sme(web)                                           # both days are new: the newest is read first
            K.bse_sme(web)
            st = K.load("bse-sme.json", {})
        finally:
            K.DATA, K.weekdays_back = keep, days
        self.assertEqual(st["main"], {"544937": ["National Stock Exchange of Ind", "INE721I01024", 1850, "2026-09-25", "NSE"]})
        self.assertEqual(st["old"], {"526433": ["ASM TECHNOLOGIES LTD.", "INE867C01010", 6879.45, "2026-09-24", "ASMTEC"]})   # long listed, on BSE alone
        self.assertEqual(st["first"]["544937"], ["2026-09-24", 1800, 1818])
        self.assertEqual(st["first"]["545072"], ["2026-09-24", 100.08, 100.57])
        self.assertEqual((st["act"], "534708" in st["first"], st["co"]["534708"][2]), ({"545072": "2026-09-25"}, False, 9))


class Live(unittest.TestCase):
    NOW = dt.datetime(2026, 12, 26, 11, 0, tzinfo=L.IST)

    def test_closed_kept_withdrawn_dropped(self):
        bids = {"dataList": [{"srNo": "1", "category": "Qualified Institutional Buyers(QIBs)", "noOfShareOffered": "100", "noOfTotalMeant": "178.0"},
                             {"srNo": "2", "category": "Total", "noOfShareOffered": "100", "noOfTotalMeant": "64.76"}]}
        web = Web(("ipo-active-category", bids))
        old = [{"sym": "CARLINDIA", "status": "open", "close": "2026-12-21", "sub": {"qib": 0.28, "total": 2.32}}, {"sym": "GONE", "status": "open", "close": "2026-12-28"},
               {"sym": "OLD", "status": "closed", "final": True, "close": "2026-10-01"}, {"sym": "NEXT", "status": "upcoming", "close": "2026-12-30"}]
        got = {i["sym"]: i for i in L.carry(web, old, set(), {"open": True}, self.NOW)}
        self.assertEqual(sorted(got), ["CARLINDIA", "NEXT"])          # NEXT stays: NSE refused the upcoming list this time
        c = got["CARLINDIA"]
        self.assertEqual((c["status"], c["final"], c["sub"]["qib"], c["sub"]["total"]), ("closed", True, 178, 64.76))

    def test_lot_size(self):
        self.assertEqual(L.lot_size([{"title": "Price Range", "value": "Rs.404 to Rs.425"}, {"title": "Bid Lot", "value": "35 Equity Shares and in multiples thereof"}]), 35)


class Sebi(unittest.TestCase):
    def test_document_address_in_capitals(self):
        # Oswal Cables, 21 Dec 2026: the address ends in ".PDF"
        page = "<iframe src='../../../web/?file=https://www.sebi.gov.in/sebi_data/attachdocs/dec-2026/1797933083646.PDF' width='100%'></iframe>"
        row = '<tr><td>Dec 21, 2026</td><td><a href="https://www.sebi.gov.in/filings/public-issues/dec-2026/oswal_1.html">Oswal Cables &amp; Wire&#39;s Limited- RHP</a></td></tr>'

        class Opener:
            def __init__(self, *a, **k):
                self.n = 0

            def __call__(self, req, timeout=0):
                Opener.sent = getattr(Opener, "sent", []) + [req.data.decode()]
                return io.BytesIO(("<table>" + (row if "nextValue=0" in req.data.decode() else "") + "</table>").encode())
        keep, was, data = F.urllib.request.urlopen, F.time.sleep, F.DATA
        import tempfile
        F.DATA = tempfile.mkdtemp()
        F.urllib.request.urlopen, F.time.sleep = Opener(), lambda s: None
        try:
            F.fetch_sebi_rhps(Web(("oswal_1", page.encode())), max_pages=2)
            with open(os.path.join(F.DATA, "rhps.json"), encoding="utf-8") as f:
                it = json.load(f)["items"]
        finally:
            F.urllib.request.urlopen, F.time.sleep, F.DATA = keep, was, data
        self.assertEqual([(i["company"], i["id"]) for i in it], [("Oswal Cables & Wire's Limited", "1797933083646")])
        self.assertIn("nextValue=0", Opener.sent[0])


if __name__ == "__main__":
    B.time.sleep = lambda s: None          # one clock module, shared by the three jobs
    unittest.main(verbosity=1)
