# Running as a scheduled task

These are the defaults for running the skill as a recurring scheduled task: a signal check on
weekdays and a retrospective on Saturdays. The task prompt only has to name the securities.

Contents: [Prompt and overrides](#prompt-and-overrides) · [Setting up the task](#setting-up-the-task) ·
[Every run](#every-run) · [Part A: signal check](#part-a-signal-check-monday-to-friday) ·
[Part B: retrospective](#part-b-weekly-retrospective-saturday)

## Prompt and overrides

Minimal prompt (in the user's language):

```
Run the buy-or-wait skill as a scheduled task for:
- <name, ticker or ISIN>
- <name, ticker or ISIN>
```

- **Securities** come only from the task prompt. There is no default list. If the prompt names
  none, stop, say so in the closing note and do not notify.
- **Everything else** has a default in this file. Whatever the prompt says about a setting
  replaces that default; anything additional is done on top; everything not mentioned stays as
  described here. Examples: "no charts", "also notify on DON'T BUY", "no retrospective",
  "chart range 30 days", "log: <link>".
- Overrides change how the task runs, not how the verdict is reached: the assessment rules in
  `SKILL.md` keep applying (e.g. news never upgrades a verdict to BUY).

| Setting | Default |
|---|---|
| Schedule | Monday to Saturday, 08:45 in the user's time zone |
| Monday to Friday | Part A: signal check |
| Saturday | Part B: weekly retrospective, no signal check |
| E-mail notification | only for a BUY signal and after each retrospective |
| Log | Claude Docs document "Buy-or-Wait Log" |
| Chart range and key figures | last 14 closes |
| Daily charts | one per security, in the run's output only, not in the log |
| Retrospective charts | one per security, in the log |
| Language | language of the task prompt |

## Setting up the task

Only when the person asks to create or change the scheduled task (never during a scheduled run):

- Create it with the available scheduling tool: cron `45 8 * * 1-6` in the user's time zone
  (e.g. `CRON_TZ=Europe/Berlin 45 8 * * 1-6`), a fresh session for each run, and e-mail
  notifications turned on, unless the person wants something else. Ask for the time zone if it
  is unknown.
- The schedule and the e-mail channel are settings of the task itself. A different time in the
  prompt text alone has no effect: change the task's schedule.
- Use the minimal prompt above plus only the overrides the person asked for. Do not copy the
  defaults into the prompt, otherwise later skill updates do not reach the task.
- The task needs the skill, Python 3 with network access to Yahoo Finance, web search and the
  Claude Docs connector (for the log).
- If no scheduling tool is available, give the person the prompt and the settings to enter.

## Every run

**Day:** first determine today's date and weekday in the time zone of the task's schedule (if
unknown, the user's time zone). Monday to Friday → Part A, Saturday → Part B. On a Sunday, or
when started manually, run Part A unless the prompt asks for the retrospective.

**E-mail rule:** a notification (`PushNotification`, delivered by e-mail) is sent in exactly two
cases:

1. Part A: at least one security has the final signal 🟢 BUY.
2. Part B: the retrospective is finished.

In all other cases, including 🟡🔔 WAIT, do not call `PushNotification` and do not use the status
`proactive` for messages or files. Send at most one notification per run.

**Signal emojis** (log, messages, notification, closing note): put the emoji directly before the
signal: 🟢 BUY, 🔴 DON'T BUY, 🟡 WAIT. If news held back a buy signal, add 🔔 (🟡🔔 WAIT).
Translate the labels as described in `SKILL.md`. Retrospective ratings: ✅ good, ❌ bad, ➖ neutral.

**Log:** a Claude Docs document titled "Buy-or-Wait Log" with the sections "Daily signals" and
"Weekly retrospectives" (translated into the task's language, e.g. German "Tägliche Signale" and
"Wochen-Retrospektiven").

- Use the document linked in the prompt. Otherwise find it by its title in the user's own
  artifacts (e.g. the artifact list tool with a title query). If several match, take the most
  recently changed one that has these two sections.
- Create it with the title and the two empty sections only if the search worked and found
  nothing. If the search itself failed, do not create a second log: treat it as a logging failure.
- Before the first write, read the Docs guide (`topic.index`), then the document's outline to get
  the current ids of the two headings. Append new entries at the end of the matching section
  (insert with side `end` on the heading). Never change or delete existing entries.
- If logging fails, continue with the evaluation and notification and mention the failure in one
  sentence.

Where the instructions name a tool that is not available (`SendUserMessage`, `SendUserFile`,
`PushNotification`), put the same content into the normal answer.

## Part A: signal check (Monday to Friday)

### Determine the signals

Apply the workflow in `SKILL.md` (steps 1 to 4) to each security separately. The output format
below replaces step 5. If the prompt gives a ticker, use it directly; if an ISIN given with it
resolves to a different one, only note that under "Anomalies".

News check, in addition to step 3 of `SKILL.md`:

- Always include month and year in the search query and only use results from the last 14 days
  (this age limit does not apply to verifying rate decisions).
- Log rate decisions that have already happened with their result (e.g. "+25 bp"). To verify
  them, search specifically for the meeting in the user's language (e.g. "Fed rate decision
  <month year>"). A result counts as verified if two sources dated in the current or previous
  month agree; otherwise mark it "not verified". If sources contradict each other, name both with
  their dates.

**Exchange closed today (holiday):** if the home exchange of a stock or ETF is closed and
`price_date` equals the price date in its last log entry, do no new news research for it. Log only
the security, ticker, price with date, the previous signal (with emoji) and the note "no trading
since <date>". The overview line, the message and the chart are still created.

### 14-day figures and charts

Take the last 14 values of `last_30_closes` (stocks and ETFs: 14 trading days, crypto: 14 calendar
days). Calculate with Python: change from the first to the last value in % (one decimal place),
minimum and maximum. Match the values to their dates using the price history; do not count days by
hand.

Create one small line chart per security as PNG with Python/matplotlib (separate charts because
price levels differ):

- about 8 × 2.5 inches, 150 dpi
- x-axis: dates of the 14 values (format as usual in the user's language, e.g. DD.MM.); y-axis:
  close in the listing's currency, scaled to min–max, not starting at 0
- line in neutral gray; last point highlighted in the signal color (green = BUY, red = DON'T BUY,
  amber = WAIT) and labeled with its price; the signal at the top right in the same color
- title: "<short name> – 14 days (±x.x %)"

Look at each PNG after creating it (title, axes, nothing cut off or overlapping). If a chart
fails, continue without it and note that under "Anomalies".

### Log entry

Write an entry on every run, also without a buy signal, without charts and as lists, not tables.
Append under "Daily signals":

- Heading `### YYYY-MM-DD (weekday)`.
- Overview, one line per security: emoji, short name, price, 14-day change, and a short
  description in half a sentence, e.g. "🟡 <short name> – 132.66 EUR, 14 days +4.0 % – uptrend
  intact, but at the 52-week high, no pullback".
- One bullet per security with:
  - name, ticker, price with currency and time of the price data; for stocks and ETFs, whether
    the price is the previous day's close
  - signal (with emoji, bold)
  - the key figures behind the signal (e.g. distance to high and averages, weekly/monthly change,
    volatility) and the 14-day range (min–max)
  - news/events considered, and the reasoning in 1–2 sentences
  - the script's raw signal (`pre_assessment.verdict` and `score`) and, if news changed it,
    "🔔 Buy signal held back because of …"
- One bullet "Anomalies": everything that was unclear, contradictory or error-prone while running
  the skill (ticker hard to find, data gaps, ambiguous instruction); otherwise "none".

### Output and notification

After logging, go through the securities in the order of the prompt. For each one, first the text,
then directly its chart:

1. `SendUserMessage` with its overview line and one sentence of reasoning.
2. `SendUserFile` with only its PNG (display `render`; status `proactive` if this security is on
   BUY, otherwise `normal`; caption = short name).

Then:

- **At least one BUY:** call `PushNotification` with a short summary starting with 🟢: which
  securities are on BUY, with current price, 14-day change and 1–2 sentences of reasoning. Then
  briefly list the other signals (emoji and short description), mention that the charts are in the
  session, and add the link to the log.
- **No BUY:** finish with a brief closing note such as "No buy signal today – details and charts
  above", without repeating the overview lines and without a notification.

## Part B: weekly retrospective (Saturday)

Goal: find weaknesses in this skill and in the task prompt, and propose concrete improvements.

### 1. Collect data

- All entries of the past week (Monday to Friday) under "Daily signals", and the previous weekly
  retrospectives for trends across several weeks.
- The current `SKILL.md`, this file and the script.
- The current prompt of this scheduled task, if a tool can list scheduled tasks; otherwise the
  prompt of this run.
- The actual prices of the week up to the last close (crypto: up to today), from the same data
  source and tickers as the signals.
- For the four-week review: the entries under "Daily signals" from the week four weeks before the
  current one (its Monday minus 28 days, through Friday; e.g. on Saturday 2027-01-16 the week
  2026-12-14 to 2026-12-18), and the daily closes from then up to the last close (crypto: up to
  today).

### 2. Rate each daily signal

- **Which entries count:** do not rate stock and ETF entries for days without trading on the home
  exchange (normally noted as "no trading since <date>"; the rule also applies if the note is
  missing), and leave them out of the hit rate. If there were several runs on one day, rate only
  the first and mention differing signals of the later runs.
- **Reference price:** the price logged in the daily entry. Exception: if the home exchange of a
  stock or ETF was not yet open at the time of the run, the logged price could no longer be
  traded; use the opening price of the signal day instead (open of the first hourly candle, Yahoo
  chart API, `interval=60m`). For crypto it is always the logged price.
- Compare the reference price with the prices afterwards until the end of the week, in %: the
  final price and the lowest later price. The band is ±1 daily volatility around the reference
  price (`annualized_60d_pct` / √252, crypto / √365).
- **Neutral:** only if the final price **and** the lowest later price are both within the band.
- **Otherwise:** DON'T BUY/WAIT was good if the lowest later price is below the band, else bad.
  BUY was good if the entry was not clearly more expensive than the lowest later price of the
  week, else bad. Mark false signals and missed opportunities.
- For crypto use daily closes (00:00 UTC). If the daily close of a trading day is missing for a
  stock or ETF (`close` = null), use the last hourly close of that day (Yahoo chart API,
  `interval=60m`) and mark that in the table.
- Consistency: signal changes without a recognizable reason, contradictory reasoning, wrong
  tickers or prices, data gaps? How were news and events considered, and should they have changed
  the signal?
- Do not draw strong conclusions from a single week. Say what may just be noise, and base
  proposals on patterns across several weeks where possible.

**Four-week review:** the weekly rating covers at most five days, but the skill assesses an entry
for a few weeks to months. So additionally rate the signals of the week four weeks ago, separately
from the weekly rating and not counted in its hit rate. One row per security:

- **Signals:** all signals of that week. The first signal day is the first day with an entry that
  counts under the rules above; its signal is the one that is rated. Mention differing signals of
  later days.
- **Key figures:** the reference price of the first signal day (same rule as above), and in % from
  it: the change until the last close (crypto: today's price), and the lowest and the highest
  daily close since then, including the close of the signal day itself.
- **Neutral band:** ±1 monthly volatility around the reference price (`volatility.monthly_pct` from
  `analyze.py <symbol> --as-of <first signal day>`).
- **Rating:** as in the weekly rating, with this band, the last close (crypto: today's price) as
  the final price and the lowest daily close since then as the lowest later price.
- **Missing entries:** if that week has no entries at all, or the log cannot be read, skip the
  review and say so in one sentence. If only some days are missing, use the ones that exist. If a
  single security has no entry that counts, leave out its row and name it.

### 3. Derive improvements

Separate them by where they belong:

- **Skill:** thresholds, indicators, data retrieval, ticker resolution, handling of news, output
  format, clarity of instructions, and the scheduled-task defaults in this file (notification
  logic, log format, charts, time).
- **Task prompt:** only the selection of securities and the overrides.

For the most useful changes (at most 3, and only with a solid basis) write a ready-to-use,
self-contained prompt for Claude Code as a code block. It must work without knowing this
retrospective and contain: goal, reasoning with the concrete observations (data/days), affected
files or passages, the desired change, acceptance criteria and how to test it.

- Skill changes go into the skill's GitHub repository, following that repository's own
  contribution and Git rules.
- Prompt changes update the existing scheduled task (give its name and, if known, its id) and
  state the full new prompt text or the exact passages to change.

Base proposals on thresholds and signal rules only on the four-week review (this one and those in
earlier retrospectives), never on the weekly rating. If it was skipped and there are no earlier
ones, make no such proposals.

Without a solid basis, say so clearly and write no prompts. Only propose changes; do not change
the skill or the task during the run.

### 4. Log entry

Append under "Weekly retrospectives" an entry `### Week <no.> (<Monday>–<Saturday>)` with:

- a short conclusion (2–3 sentences)
- a table of the daily signals: signal (with emoji), logged price, reference price (see step 2; the
  same as the logged price unless the opening price is used), change of the final price and of the
  lowest later price from the reference price, rating (✅ / ❌ / ➖, or "not rated")
- directly below it, the charts (see below)
- a short table "Four-week review" (title in the task's language), without charts of its own: per
  security the signals of that week, first signal day with reference price, change until today,
  lowest and highest daily close since then in %, neutral band, rating; or the one sentence saying
  why it was skipped
- the proposed improvements (skill / task prompt) and the Claude Code prompts as code blocks

If fewer than five days were logged, evaluate the ones that exist and name the gap.

**Charts:** read the Docs guide on charts first (`topic.charts`, as a separate call) and follow
it. One line chart per security: x-axis = days of the week (stocks and ETFs: trading days Monday
to Friday, crypto: Monday to Saturday), y-axis = daily close in the listing's currency (the same
prices and replacement rule as above). Mark the logged price on each signal day as a point in the
signal color, with a legend. Title: "<short name> – week <no.>" with the weekly change in %. Check
each chart with a screenshot read as described in the guide. If a chart fails, continue without it
and mention that in one sentence in the entry and in the closing note.

### 5. Output and notification

- Give the results with `SendUserMessage` (status `normal`) and as the closing note: hit rate of
  the week (✅/❌/➖ counted, without entries that are not rated), the 2–3 most important findings,
  the proposed improvements as bullet points, the Claude Code prompts in full as code blocks, and
  the link to the log (the charts are there).
- Then always call `PushNotification` with a short summary starting with "📊 Weekly
  retrospective": hit rate, the most important finding, number of proposed improvements and the
  link to the log. Send it also if there are no proposals or logging failed (then say so).

End every notification and closing note, in both parts, with one short line: automated signal
check, not investment advice.
