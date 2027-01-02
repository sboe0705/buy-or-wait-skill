# buy-or-wait

A [Claude Skill](https://docs.claude.com/en/docs/agents-and-tools/agent-skills/overview) that gives a clear entry recommendation for a stock, ETF or cryptocurrency: **🟢 BUY**, **🔴 DON'T BUY** or **🟡 WAIT**.

It is based on real daily prices from Yahoo Finance (no API key needed) and a transparent, rule-based chart analysis: trend (SMA200), distance to the SMA50 relative to volatility, RSI(14), stabilization after dips, volatility regime and, for stocks, upcoming earnings.

For live analyses the skill also checks current news and upcoming market-moving events (central bank meetings, elections, large IPOs, geopolitical escalation) via web search. A major event within the next two weeks turns a BUY into WAIT; news never upgrades a verdict. The investment horizon is a few weeks to months.

Example questions:

- "Should I buy Nvidia now?"
- "Is Bitcoin worth it right now?"
- "Is the MSCI World expensive at the moment?"
- "Should I have bought Nvidia in June 2024?"

> Not investment advice. Price analysis plus news check, no fundamentals.

## Installation

### Claude Code

```bash
./install.sh
```

Copies the skill to `~/.claude/skills/buy-or-wait` (or `$CLAUDE_CONFIG_DIR/skills`). More options:

```bash
./install.sh --link        # symlink instead of copy, for development in the repo
./install.sh --target DIR  # different skills directory
./install.sh --uninstall   # remove again
```

### Claude.ai / Claude Desktop

Download [`buy-or-wait.zip`](https://github.com/sboe0705/buy-or-wait-skill/releases/latest/download/buy-or-wait.zip) from the latest release and upload it in Claude's skill settings.

**Requirement:** Python 3 (standard library only).

## Running as a scheduled task

The skill can run as a recurring scheduled task in Claude. The task prompt only needs the securities:

```
Run the buy-or-wait skill as a scheduled task for:
- EUNL.DE
- BTC-EUR
```

Or just ask Claude: "Set up a scheduled buy-or-wait check for EUNL.DE and BTC-EUR."

Defaults: Monday to Saturday at 08:45 in your time zone. Weekdays bring a signal check with 14-day charts, Saturdays a retrospective of the week's signals plus a review of the signals from four weeks earlier. Everything is logged in a Claude Docs document ("Buy-or-Wait Log"). E-mails are only sent for a BUY signal and after each retrospective.

Add a line to the prompt to override or extend a default, e.g. "No charts" or "Also notify on DON'T BUY". The time and the e-mail channel are settings of the task itself. All defaults: [`scheduled-task.md`](buy-or-wait/references/scheduled-task.md).

## Using the analysis script directly

```bash
python3 buy-or-wait/scripts/analyze.py NVDA
python3 buy-or-wait/scripts/analyze.py BTC-EUR
python3 buy-or-wait/scripts/analyze.py NVDA --as-of 2024-06-18
python3 buy-or-wait/scripts/analyze.py --search "Rheinmetall"
```

The output is JSON with indicators and a pre-assessment (`pre_assessment.verdict`, `score`, `signals`).

## Development

```bash
./build.sh
```

Checks `SKILL.md` and the scripts and builds `dist/buy-or-wait.zip`: the skill folder including `LICENSE`, importable directly as a skill. The file name is version-independent, so `releases/latest/download/buy-or-wait.zip` always points to the latest build.

Test cases for skill evals live in `buy-or-wait/evals/` and are not shipped. A `v*` tag triggers a release via GitHub Actions; `./release.sh` suggests the next version, runs the checks and pushes the tag.

## License

[Apache License 2.0](LICENSE) · Copyright 2026 Sebastian Böhm. The skill package contains `LICENSE` and `NOTICE`.
