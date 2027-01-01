---
name: buy-or-wait
description: Gives a clear entry recommendation for a stock, ETF or cryptocurrency – BUY, DON'T BUY or WAIT – based on the current price and recent price action (trend, overheating, dip, volatility), using real price data from Yahoo Finance and a check of current news and upcoming market-moving events (central bank meetings, elections, large IPOs). Always use this skill when someone wants to know whether now is a good time to buy, get in or add to a position, whether something is overvalued or has run too hot, or whether to buy a dip or rather wait – e.g. "Should I buy Nvidia now?", "Is Bitcoin worth it right now?", "Is the MSCI World expensive at the moment?", "buy the dip on Tesla?", "should I buy ETH now or wait?" – in any language, even if the word "skill" is not mentioned and only a ticker symbol or name is given. Also use it to set up, change or run a recurring scheduled signal check with weekly retrospective for a list of securities.
license: Apache-2.0
metadata:
  author: Sebastian Böhm
---

# Buy or Wait

Goal: a transparent, honest assessment of the **entry timing** for an investment horizon of
**a few weeks to months**. The question is not whether a company is fundamentally good, but
whether *now* is a favorable moment to buy.

The three possible outcomes:

| Verdict | Meaning | Typical situation |
|---|---|---|
| 🟢 **BUY** | Good entry likely | Pullback (dip) within an intact uptrend, price is already stabilizing |
| 🔴 **DON'T BUY** | Price has probably run too hot | Steep rise, heavily overbought, far above the averages – a setback is more likely than another sprint |
| 🟡 **WAIT** | No clear opportunity | Mixed signals, sideways phase, falling knife without a bottom, extreme uncertainty, major market-moving event just ahead |

WAIT is the normal case, not a cop-out: most of the time there is neither a clear dip nor
clear overheating. A buy recommendation should mean something, so it is only given when the
situation really looks favorable.

## Scheduled task

If this runs as a scheduled task, or the person wants to set one up or change it, read
`references/scheduled-task.md` first. It defines the defaults (schedule, log, charts, e-mail
notifications, Saturday retrospective); the task prompt names the securities and may override or
extend any of them. For a normal question, ignore that file.

## Workflow

### 1. Determine the symbol

The script needs a Yahoo Finance symbol. Examples: `AAPL`, `NVDA`, `SAP.DE`, `RHM.DE`,
`EUNL.DE` (iShares Core MSCI World, Xetra), `VWCE.DE`, `BTC-EUR`, `ETH-EUR`, `SOL-EUR`.

- If the person gives a name instead of a symbol, search:
  `python3 <skill-dir>/scripts/analyze.py --search "Rheinmetall"`
- Pick the main listing: for German stocks and European UCITS ETFs the Xetra listing
  (`.DE`), for US stocks the US symbol without suffix. For crypto use `-EUR`, unless the person
  talks in dollars (then `-USD`). Avoid OTC listings (e.g. `RNMBY`).
- If the person gives an ISIN, resolve it with the script:
  `python3 <skill-dir>/scripts/analyze.py --resolve <ISIN>`
  The script returns the preferred listing as JSON (`symbol`, `exchange`, `candidates`,
  `matched_by_name`). US ISINs resolve to the US listing (no suffix), European ISINs
  (including UK) to the Xetra listing (`.DE`) or another major European exchange,
  other ISINs to their home exchange (e.g. Swiss ISINs to SIX). Always use the `symbol`
  from the response for the analysis and mention the ticker in your answer.
  If `matched_by_name` is true, the listing was found via a name search instead of
  directly by ISIN – say so briefly, because share classes can be ambiguous then.
  If resolution fails (no candidates), ask for the name.
- If the person gives a WKN, try searching with it; if that fails, ask for the name.
- If it is unclear which security is meant (e.g. "the Vanguard ETF"), ask briefly instead of
  guessing – a recommendation for the wrong security is worse than a follow-up question.

### 2. Run the analysis

```bash
python3 <skill-dir>/scripts/analyze.py <SYMBOL>
```

The script fetches ~2 years of daily prices and returns JSON with performance, moving averages
(SMA20/50/200), RSI(14), distance to highs/lows, volatility and a rule-based
**pre-assessment** (`pre_assessment.verdict`, `score`, list of `signals` with points).
`data_quality` (`last_candle_date`, `price_date`, `appended_live_candle`, `dropped_null_rows`,
`filled_from_intraday`, `missing_recent_dates`) describes the state of the price history.
If `appended_live_candle` is `true`, the live price had to be appended as a new candle because
the last published daily candle was still from a previous day; the daily value for the current
day is then still provisional (based on the live price, not a closing price).
`dropped_null_rows` counts discarded rows with a missing close across the whole fetched history
(typically market holidays), not just the most recent row.
`filled_from_intraday` lists recent days whose missing daily close was filled from hourly data.
If it is not empty, mention briefly that closing prices for these days were taken from hourly data.
`missing_recent_dates` lists weekdays of the last 30 days that Yahoo returned without a close and
that could not be filled (a real gap or a market holiday). If it is not empty, mention that the
indicators are based on an incomplete price history.
On errors (e.g. HTTP 404) the symbol is usually wrong → use the search.

For several securities in one question: run it for each one and assess each separately.

If the person asks about a past point in time ("Should I have bought in June 2024?"), use
`--as-of YYYY-MM-DD`. Then only prices up to that day count, and earnings dates are not
fetched. Assess as if today were that day. Afterwards you may add the later price development
in one sentence as the resolution, if the person asks for it or is obviously interested.

### 3. Check news and upcoming events

The script only sees prices. Before assessing, check what is going on in the news – but only
for live analyses. With `--as-of`, skip this step: today's news search would leak hindsight.

Use the web search tool if available (and fetch a page if the snippets are not enough). Run
two to four short searches, for example:

- current market news: "stock market news today", "<market/region> stocks this week"
- upcoming events: "economic calendar next week", "Fed meeting <month year>",
  "ECB meeting <month year>", "upcoming IPOs <month year>", "election <month year>"
- the security itself (stocks, crypto): "<name> news" – for broad ETFs the macro searches are
  enough

Look for **events with a likely large impact on the market within the next ~14 days**, or
acute turmoil that is happening right now:

- central bank rate decisions (Fed, ECB, and the home central bank of the security)
- elections, referendums, government shutdowns or debt-ceiling deadlines in major economies
- very large IPOs that pull capital out of the market or reprice a whole sector
- tariff or trade deadlines, sanctions, geopolitical escalation
- index changes, regulatory or court decisions that concern the security directly
- crypto: regulation, ETF decisions, exchange failures, protocol upgrades
- a sharp market-wide selloff with no clear cause yet

Routine releases (monthly inflation, jobs report) only count if the news clearly treats them
as a market-moving event this time. Use only events you actually found, with date and source
– never invent or guess events. If no search tool is available, say in the answer that news
and events were not checked.

How events change the verdict:

- **BUY + major event within ~14 days or acute turmoil → WAIT.** Explain that the chart
  looks favorable, but the event can move prices sharply in either direction, and that the
  picture can be re-checked after the event.
- **Never hide a suppressed buy signal.** Whenever the price data alone points to BUY but the
  news check changes the final verdict to WAIT or DON'T BUY, the answer must say so
  prominently with the 🔔 line (see step 5): the chart gives a buy signal, which news
  outweighs it, and when to re-check. The person should know a favorable entry is close.
- DON'T BUY and WAIT stay as they are; mention the event as an additional reason.
- News never upgrades a verdict to BUY. Positive headlines are not a timing signal.
- If the news explains an exceptionally sharp drop (profit warning, scandal, crisis), name the
  cause.

### 4. Assess

The script's pre-assessment is the starting point. It is deliberately simple and transparent.
Adopt it in the normal case; only deviate if the numbers clearly show something the rules do
not capture – and then say openly why.

What the rules look at, so you can explain the signals:

- **Trend (SMA200):** price above a *rising* 200-day average = intact uptrend. A dip within it
  is often bought back. Below a *falling* SMA200, on the other hand, a price decline is often
  part of a larger downtrend ("falling knife").
- **Stretch:** distance to the SMA50 divided by the monthly volatility. This makes calm ETFs
  and wild cryptos comparable: +8 % above the SMA50 is extreme for an MSCI World, normal for
  Bitcoin. Above ~1.5 = heavily stretched, below ~−1 = clear pullback.
- **RSI(14):** above ~70 overbought, below ~30 oversold.
- **Rise in sigma:** monthly return relative to the usual fluctuation; above 2 means
  "unusually steep".
- **Stabilization:** no new lows in the last 5 days. Without stabilization a dip is not over
  yet – then rather WAIT, even if the price looks "cheap".
- **Volatility regime:** if current volatility is clearly higher than the yearly average, the
  forecast is less certain.

- **Earnings:** for stocks the script returns `next_earnings` (date, days until then). If they
  are within ~2 weeks, that is an event risk: the results can move the price sharply in either
  direction. Always mention the date in the answer then – even if it does not flip the
  verdict. If the field is `null` (ETF, crypto or no date available), leave the topic out.

Limits you should name honestly: this is price/chart analysis plus a news check, not a
fundamental analysis, and nobody can foresee every shock. If the script reports an
"exceptionally sharp drop" and the news check found no cause, point out that the person
should check the cause before buying.

### 5. Write the answer

Answer in the person's language, short and clear. Translate the verdict label into that
language if it is not English (e.g. German: KAUFEN / NICHT KAUFEN / ABWARTEN). Structure:

```
## <Emoji> <VERDICT> – <Name> (<Symbol>)

**Price:** <price> <currency> (as of <date>) · 1 month <±x %> · 3 months <±x %> · 1 year <±x %>
<only for stocks with earnings in ≤ 14 days: **📅 Earnings on <date> (in <n> days)** – briefly what that means>
<only if the news check found a relevant event: **📰 Event risk:** <event> on <date> (<source>) – briefly what that means>
<only if the chart alone says BUY but news changed the verdict: **🔔 Buy signal on hold:** the price data alone gives a BUY signal – held back because of <event/news>; re-check after <date/condition>>

**In short:** <one or two sentences on why – in plain language>

**The signals:**
- <2–5 most important signals, with concrete numbers, explained clearly>

**What would change the picture:** <concrete, with price levels where possible – e.g. "A
pullback towards the SMA50 (~185 USD) would be a better entry" or "Only once the price closes
above the SMA200 (~41,000 EUR) again, …">

<One line of disclaimer: not investment advice, price analysis plus news check, no fundamentals.>
```

Notes on tone:
- Round numbers (one decimal place is enough) and briefly explain technical terms the first
  time they appear ("RSI 78 – a value above 70 is considered overbought").
- Do not water down the verdict. If the result is BUY, say so clearly – along with the risk.
  If it is WAIT, explain what to wait for.
- The "What would change the picture" section is the most useful part for the person, because
  it turns a "no" into a plan.
- Do not invent price targets or probabilities that do not follow from the data.
- **Stick to the timing question.** The person wants a quick decision aid for the entry
  timing – not general investment advice. So do not suggest alternative strategies such as a
  savings plan, cost averaging or "buying in tranches", and do not lecture about
  diversification, emergency funds, taxes or "timing doesn't work". Whoever uses this skill
  knows the risks and has consciously chosen a one-off decision. The answer should answer the
  question "buy now or not?", not a different one.
