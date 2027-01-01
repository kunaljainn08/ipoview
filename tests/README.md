# Accuracy test set

`answer-keys/` holds the checked figures for real RHPs: revenue, finance costs, D&A, profit after tax, cash flows
(and net worth, borrowings, cash or capex where checked by hand), in ₹ crore, for the last three financial years,
plus the objects of the offer and the listed peers IPOView found.

Each key was built from the RHP's restated financial statements with a separate PDF text tool and checked by hand
wherever the two disagreed (`note` in each file says what was checked). Before any change to IPOView's reader is
published, every RHP in the set is read again and every figure must match its key.

| Key | Company | Notes |
|---|---|---|
| atomberg | Atomberg Technologies | consumer appliances, loss-making |
| lalbaba | Lalbaba Engineering | own EBITDA definition (shown as a note in the report) |
| oyo | Oravel Stays (OYO) | KPI tables in ₹ million |
| jio | Jio Platforms | very large numbers, "30th June" style headings |
| orientcab | Orient Cables | roman-numbered statement rows |
| nse | National Stock Exchange | pure offer for sale, discontinued operations |
| mehta | Mehta Hitech Industries | stub-period heading printed below the year headings |
| svatantra | Svatantra Microfin | NBFC-MFI, single object stated in text |
| monomark | Monomark Engineering | figures in ₹ lakh, balance sheet continued across pages |
| encube | Encube Ethicals | pure offer for sale, six-month stub columns |
| tmc | TMC Transformers | peer table with wrapped basis column |

`facts.json` holds what else was checked by hand for 21 offer documents (Carlsberg India, Supreet Chemicals and Shriram Food in full): bidding, allotment
and listing dates against NSE's own list, the size of the issue, promoters before and after it, the newest months, one-time items, customers,
suppliers, exports and capacity by period, contingent liabilities and the serious warnings. `check_facts.py` loads each RHP in the page and
compares. It then reads the finished PDF note of each company and fails on empty or broken values, words split by the PDF, a sentence
printed twice and, for a share that has listed, any page that still values it at the issue price or talks about bidding. `note` and
`never` in `facts.json` are words a note must, or must not, print: each stands for a mistake that was once made. Last, every IPO in
`data/ipos.json` has to find its own share by name, and nothing at all when it is taken out as if it had not listed yet; the made-up
results and price files in `samples/` have to be read as a visitor uploads them; a result filed after listing has to be marked on the
RHP's own definition of EBITDA; layouts that were once misread are kept as small made-up tables (columns of change beside the years, a figure
on a line of its own, brackets and numbering in a label; and what RHPs read for the first time brought up: a subsidiary's net worth beside the
company's, the 20% that promoters lock in, the parts of an object, names and figures broken over several lines, a table of the peers' KPIs
that contradicts the company's own figures, which has to be left out, and a table that moves from an opening to a closing balance, whose cash
flows were once printed as borrowings, a stake of outside shareholders that only the whole balance sheet proves, a timetable that runs over the page,
sellers named in an annexure, plans whose heading runs over two lines, an offer for sale given in shares beside a fresh issue in rupees, little
tables of capacity headed by their product, a capacity in tonnes that was once printed in rupees); every numbered point of the report has to start on a page of its own, with space above the foot, no
page nearly empty and nothing sticking out of a page or a box; and no two functions may share a name:

    python3 tests/check_facts.py FOLDER_WITH_RHP_PDFS [names]

`check_facts.py` also saves every report with something typed in it, opens it again and fails unless it is the same report to the letter.
`check_saved.py` uses the saved reports the way a visitor does: a refresh, two companies, an entry from an older version, two tabs, a full or
blocked browser, the backup file on another computer and a foreign file with markup in it; and the score record, where a score made on or
after the first trading day must never count:

    python3 tests/check_saved.py FOLDER_WITH_RHP_PDFS

`check_page.py` opens each of the 15 pages through the five main tabs, looks at the tabs on six screen widths, and opens a second RHP while the
peers of the first are still loading, when nothing of the first may end up in the second. It also lays out a report of made-up points (a short one,
one of a page and a half, one a few lines too long, a long table, a block taller than a page) and checks the pages:

    python3 tests/check_page.py FOLDER_WITH_RHP_PDFS

`test_jobs.py` checks the data jobs without the internet: NSE's and BSE's price files, results filed as XBRL, splits, bonus and rights
issues, SEBI's list of RHPs, live subscription and the BSE listings:

    python3 tests/test_jobs.py

The RHP PDFs themselves are not stored here (they are large); they are on SEBI's website. In place of a PDF the folder may hold the document's
text as `name.json` (`{"pages": […], "grid": […]}`, as the page reads it).
