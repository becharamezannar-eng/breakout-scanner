# Bechara's Market Scanner & Trading Assistant

**Mission:** daily market intelligence, breakout detection, portfolio monitoring and trading insights,
using the uploaded trading books and live financial data.

## Data sources
- The six trading books (rules mapped in `BOOK_RULES.md`): Murphy, *Technical Analysis of the Financial Markets*;
  Hougaard, *Best Loser Wins*; Douglas, *Trading in the Zone*; Allemann, *Secrets de trading d'un moine bouddhiste*;
  Krauth, *The Great Silver Bull*; Øygard, *In the Combat Zone of Finance*.
- Live market data (Yahoo Finance via yfinance; Nasdaq and Wikipedia index lists) and financial news sites.
- Portfolio: `reports/holdings.csv` (positions) and `reports/tracker.csv` (breakout trades, including manual buys).
- Ticker search box on every report page (`lookup.py`).

## Functions and where they live
| Function | Where |
|---|---|
| Daily market summary | Market review at the top of each evening report |
| Breakout scanning | `breakout_scanner.py` evening scan; radar of near-breakouts; catch-up of missed breakouts |
| Portfolio monitoring | "Your portfolio" section; open positions in the tracker |
| Ticker analysis on demand | Search box → `lookup/<TICKER>.html` |
| Code updates | This repository; every book-derived rule is commented `[Author ch.]` |
| Backtesting | `--backtest`, results in `backtest.html` |
| Morning full market brief | Morning run does a full live scan first (`--live`), then the morning check; `live_brief.json` |
| ESG scanner (separate tab) | `esg_scanner.py` -> `esg/index.html`, ESG search -> `esg/lookup/<TICKER>.html` |
| Phone app | `app/` (installable web app); see `ARCHITECTURE.md` |
| Global Intelligence & Wealth Brief (news tab) | `intel/` -> `intel/index.html`, Telegram; see `docs/INTEL.md` |
| External accounts and user portfolios | Planned (account service); see `ARCHITECTURE.md` |

## Schedule (Toronto time, GitHub Actions `.github/workflows/scan.yml`)
| Run | When | Cron (UTC) |
|---|---|---|
| Evening scan | Mon-Fri 6:00 pm (5:00 pm after Nov 1) | `0 22 * * 1-5` |
| Morning check | Mon-Fri ~10:15 am, plus ~11:15 am until Nov 1 | `15 14 * * 1-5`, `15 15 * * 1-5` |
| Backtest | Saturdays 8:00 am (7:00 am after Nov 1) | `0 12 * * 6` |
| Global Intelligence & Wealth Brief | Every day, ready by ~6:00 am | `20 9,10,11 * * *` (gated: first run after 5:00 am ET) |
Main clock (since 2026-11-16): a Claude scheduled task, "Scanner scheduler: start every run on time", starts each
run at 5:07 am (brief, daily), 10:07 am (morning check, weekdays), 5:07 pm (evening scan, weekdays) and Saturdays
(backtest), and re-checks at 12:07 pm and 7:07 pm, restarting anything that failed (phone notification only then).
Reason: GitHub's own cron started runs 7-10 hours late on Nov 13-16, 2026; the crons in scan.yml stay only as a
backup. "Scan now" and the search box run on demand.
Since 2026-11-29 the backup is useful on its own: the Claude task stopped on Nov 26-29 when the account hit its Claude
usage limit, and late GitHub runs were being thrown away by the time checks. Now a late brief still runs any time
4 am-10 pm ET if today's is missing, a late morning check runs until 3:45 pm ET, and the site update (deploy-pages)
retries once after a minute instead of failing the run.
Fixes (Dec 7): (1) a tracked stock with no new daily prices for 3 sessions is closed ("ticker may have changed") -
BIP-UN.TO and BIPC froze after Brookfield's Nov 2026 merger into BIP Inc.; (2) the morning "Buy now" always carries
a stop and target, refuses a stock that traded under the breakout level that day, and checks R:R 2+ at the live price;
(3) "market under pressure", "volume under 2x" and "bottom breakout without a big volume surge" still cost score
points and stay listed, but no longer count toward the 4-warning Buy block (backtest: these trades did as well or better).
Editing the portfolio in the app (Dec 20, 2026, Bechara's request of Dec 17):
- Portfolio tab: "+ Add a position" and an "Edit" button on each holding (change shares and cost, or Remove).
  Enter the ticker, the number of shares, and EITHER the price paid OR the date bought. With a date, the price is that
  day's close (unadjusted) from Yahoo; on a weekend/holiday, the last trading day before it, and the result says which.
- Adding a ticker you already own adds the shares and averages the cost; Edit sets the totals. New positions are
  Type "hold" (trend-monitored); an edited breakout trade keeps Type "trade". A bare ticker (e.g. RY) is tried as typed,
  then .TO, .NE, .V - the message says which listing was used.
- How it works: the app sends the changes as a GitHub run (mode "holdings", input "holding" = JSON, passed via env,
  same key as lookups: Actions read/write only, stored only in the browser). portfolio_edit.py applies them to
  reports/holdings.csv and writes reports/holdings_log.json (results shown in the app); then
  `breakout_scanner.py --portfolio-only` rebuilds portfolio.json (about 1-3 minutes in all). Changes made while one is
  saving wait and go in the next run; if a run is cancelled the app sends it again once. {"dry": true} tests without saving.
- Tests: `python portfolio_edit.py --selftest` (no internet), also in the Tests workflow and before every edit run.

Reliability (Dec 10, 2026 review of every failed run since October):
- Failures were: GitHub Pages deploy errors (21 runs, Nov 5-28; fixed Nov 29 with one automatic retry, none since),
  a news-brief self-test with a fixed date that broke on Dec 10 (7 runs; fixed: test clock pinned), and a few one-offs.
- Each part now fails alone: the scanner self-test guards only scanner runs; the brief's self-test only warns in a
  real run (a late brief beats none); a Sunday weekly-digest error can't fail the daily brief.
- Library versions are pinned (requirements.txt) except yfinance, which must stay current with Yahoo.
- Tests workflow (tests.yml): both self-tests on every code change and every Sunday, today and at +1 day to +1 year
  (tools/timetravel.py moves the clock), so a date-dependent bug shows up days to months before it can hit a run.
- Saving reports retries 6 times with back-off.
Target rule (Nov 19): when a setup goes from Buy to Hold, its target stays shown - card, tracker note and the app
(setups.json carries entry, stop and target for Buy/Hold/Take profit/Trail/Sell).
The schedule stays as is unless Bechara changes it.

Add-ons are modular: they import the core scanner and never change it (see `ARCHITECTURE.md`).

## Rules for the assistant
- Always reference both the books and live financial data before answering.
- Maintain and update the scanner code when requested; test (`--selftest`) before pushing.
- Keep the schedule active unless told otherwise.
- Only market-scanning and trading work belongs in this project.
- Not investment advice: present the evidence and the rules; decisions are Bechara's.
