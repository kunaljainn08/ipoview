# IPOView: DRHP and RHP analyser

**Live tool:** https://kunaljainn08.github.io/ipoview/

IPOView helps you read an Indian IPO offer document (RHP, DRHP or prospectus) in a structured way. The PDF is read in the browser and the file is not uploaded. The optional AI tools send only the pages or figures they check to a relay on Cloudflare Workers AI.

## What it does

Upload the RHP or DRHP. IPOView reads it, fills every tab, and builds the IPO note as a PDF. Each figure links to the page it came from.

Five main tabs, each with its own pages below it: **Report** (Report & Checks, Long-Term Case, Rating & Crux, Report Studio), **Document** (Overview, Warnings, Risk Factors, Capital Structure, Sections & Search), **Numbers** (Workbench, Peers, Benchmarks), **Listing** (Market Pulse, Anchor Book) and **Tracker**.

- **Overview, sections, risk factors:** issue details, dates, price, use of the money, promoters, and a search over the whole document.
- **Warnings:** cases, penalties, accidents and auditor remarks the RHP reports, the serious ones first, each with its page.
- **Workbench, Peers, Benchmarks:** restated figures in ₹ crore, the peers the RHP names, and every NSE-listed company in the same business.
- **Long-Term Case:** the newest months beside the same months a year ago, profit without one-time items, returns before and after the IPO money, customers and capacity by period, the profit growth a price needs, a checklist marked pass, watch or fail, what the next results must show, and the lock-in dates.
- **Saved reports:** every document you open is kept in the browser with everything you typed, and comes back after a refresh or from the list on the start page. It is read again with the current version each time, so corrections reach old reports too; your own entries are put back on top. Nothing is uploaded. **Download a backup** makes one file with all reports, scores, the watchlist and peer sets (not the PDFs, the AI passcode or the private amounts of "Plan Your Money"); **Restore a backup** reads it on another computer.
- **Tracker:** whether the scores work (the two scores of each report as they stood before its listing, beside the first-day and latest prices from the exchanges' files), a watchlist kept in the browser (price against issue, coming dates, each new result marked against its tests), and how every IPO listed on NSE since April 2025 has done.
- **Market Pulse and Anchor Book:** subscription and the anchor letter come from NSE by themselves; the unlisted price is typed in.
- **Scores:** one for listing day, one for the long term, each with its reasons.
- **IPO note (PDF):** a one-page summary first, then the long-term case, the numbers, what has gone wrong, the case for and against, the business, its industry, valuation, debt and working capital, and the sources. Every numbered point starts on a page of its own; one that needs more than a page is shared out evenly. A lender gets bad loans and capital in place of EBITDA; a draft gets a watch-list in place of the price pages.

## Peer data from NSE (automatic, for any IPO)

The Peers tab fills the peer comparison from results filed with NSE, so peer figures are not typed by hand.

- **Company figures for the whole market:** a scheduled GitHub Action (`.github/workflows/peer-data.yml`) runs every two hours and at 7:15 pm IST on weekdays. It downloads NSE's closing-price file into `data/prices.json`, and checks listed companies in turns: for each, it reads the latest two year-end results (FY26 and FY25 where filed) from NSE's XBRL, on both bases where the company files both, and writes the figures to `data/fund/SYMBOL.json`. `data/fund/index.json` lists every company with its name and industry (from NSE's Nifty Total Market list). The first full pass takes about a day; after that each company is rechecked daily.
- **In the Peers tab:** when an RHP names its listed peers, IPOView matches them to NSE companies and loads their figures and prices automatically (also the **Load the Peers Named in the RHP** button). Otherwise pick companies by **business** (NSE's own classification, SMEs marked), or type any company's name or NSE symbol under **Company**. Growth, margins, ROE, ROCE, debt/equity, P/E, EV/EBITDA and market cap are worked out from consolidated results wherever the company files them (a share price values the whole group), else standalone.
- **The company's own KPIs:** the table in Basis for Offer Price is read twice, by its text and by the place of every figure, and the two readings complete each other: names over several lines, a unit in its own column, a table that goes on over the page. Rows that come from the comparison with a peer are left out.
- **Who sells:** the cover's own sentence, or when that names nobody the table on the front page or the annexure with all the sellers. A list is used only when its parts add up to the whole offer for sale; it also gives what the promoters hold after the issue.
- **Plans:** every heading under "Our Strategies", also those that run over two lines.
- **KPIs against the peers:** the RHP's own comparison is read by the place of every figure on the page. It is used only when the company's own figures in it are the ones already read from its statements and the peers' revenue is the one in the peer table; otherwise the report leaves the table out and the health check names its page.
- **Upload filings:** a peer's results PDF or XBRL from nseindia.com or bseindia.com can still be uploaded (useful for BSE-only companies), and the day's bhavcopy for prices.
- **Ready-made and saved sets:** `data/peers.json` holds ready-made sets; sets can also be saved in the browser and downloaded or uploaded.

Figures are read exactly as filed; nothing is estimated. If NSE doesn't answer, the previous figures are kept and the job tries again on its next run (or run it from the Actions tab).

## IPO record, results since listing, live issues

- `data/ipos.json` (`scripts/build_ipos.py`, after the benchmark job): every IPO listed on NSE since April 2025 with its issue price, first day's open and close, return after 1, 3, 6 and 12 months, later splits, bonus and rights issues, industry and P/E at the issue price. New listings are added from NSE's list of past issues and its daily price file, whose "previous close" on the first day is the issue price.
- `data/qtr.json` (same script): the results each of those companies has filed since listing, quarterly or, for SMEs, half-yearly.
- `data/ipo-live.json` (`.github/workflows/ipo-live.yml`, every 30 minutes in market hours): open and upcoming issues with subscription, and issues that closed in the last 45 days with their final subscription, price band and lot size.
- `data/rhps.json`: red herring prospectuses as SEBI lists them.

## Valuation benchmarks

The Benchmarks tab, the report's Valuation Benchmarks page and the "P/E vs Industry Median" score compare the IPO with every NSE-listed company in the same business, main board and NSE Emerge (SME), not only the peers the RHP names. `scripts/build_bench.py` runs after the peer-data job and writes:

- `data/bench.json`: one line per company with its market cap, revenue, EBITDA, profit, net worth, borrowings and cash, from the latest full-year results filed with NSE.
- `data/industry.json`: NSE's four-level industry classification and listing date of every company, asked for in turns.
- `data/market.json`: P/E and P/B of every NSE index (NIFTY SME EMERGE included), month-end history, and the 10-year government bond yield from RBI's home page.
- `data/bse-sme.json`: companies listed on BSE alone (its SMEs and its main board, NSE itself among them), with their last price, from BSE's daily price file. For listings since April 2025 it also keeps the first day's open and close, and the day a split or bonus moved the price. BSE's file gives no issue price. BSE's results service refuses automatic reading, so their figures come in when a results PDF or XBRL is uploaded, or when added by hand in `data/manual.json`.

The comparison group is the same basic industry on the same board, widened (SMEs and main board together, then the industry, then the sector) until at least eight companies have a P/E. Left out of the multiples: loss-makers and one-off profits (no P/E), revenue under ₹5 crore, no trade in 30 days, filings whose own numbers disagree, and P/B and EV of companies that issued shares in a listing after their last balance sheet. P/E is price ÷ reported EPS, or market cap ÷ profit when the number of shares has changed; EV includes other owners' share of subsidiaries.

## Limits

The unlisted price (GMP) is unofficial and unregulated, and is entered by hand.
Automatic extraction uses pattern matching, so detected values depend on each PDF’s layout and should always be checked against the page shown. Scanned PDFs cannot be read. For learning and discussion only; not investment advice.

Once an IPO has listed, IPOView values it at the last closing price (NSE's, or BSE's for a share listed only there) and shows the issue price beside it. For documents from before April 2025 it stays with the issue price, because later splits and bonus issues of those shares aren't tracked.

Before a change is published, `tests/check_facts.py` reads every RHP of the test set again and compares it with facts checked by hand, `tests/check_page.py` opens every tab on a laptop and a phone, `tests/test_aicheck.js` checks how the AI check reads its answers, and `tests/test_jobs.py` checks the data jobs (see `tests/README.md`).

Built by [Kunal Jain](https://www.linkedin.com/in/kunaljainkj/), CA Finalist. Also see [CapView](https://kunaljainn08.github.io/cap-table-test/), a cap table and fundraise simulator.
