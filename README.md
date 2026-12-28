# options-journal

A trade journal for options. It reads a brokerage account's activity through
[SnapTrade](https://snaptrade.com), matches fills into closed trades, groups
legs into spreads, and shows the results on one page where each trade can carry
notes, a grade and a risk figure.

This repository is public and holds no real trades. The page it builds by
default uses made-up ones.

## See it

```bash
uv sync --dev
uv run options-journal --sample
```

That writes `build/sample.html`, which opens in any browser. The charts load
Chart.js from a public CDN, so they need a connection.

## Use it on real trades

Real data stays outside the repository, in two places.

1. `~/.config/options-journal/config.json` names the accounts and the first
   year to show.

   ```json
   {
     "year": 2026,
     "accounts": [{ "id": "the SnapTrade account id", "label": "Account A" }]
   }
   ```

   A label is part of every note's key, so renaming an account detaches the
   notes written under the old name.

2. `~/.local/share/options-journal/` holds the data. Its `activities/` folder
   takes saved replies from SnapTrade's `snaptrade_get_activities`, and the
   newest file for each account wins. Its `positions.json` holds open positions
   as rows of label, option ticker, units, price and average cost.

   ```json
   { "positions": [["Account A", "DEMO  270115P00200000", -2, 6.4, 280.0]] }
   ```

Then `uv run options-journal` writes `build/journal.html` in that data folder.
The built page holds every trade, so it is as private as the data.

## Before the first push from a clone

```bash
git config core.hooksPath .githooks
```

That turns on a check that stops a push holding an account id, an option on a
symbol the made-up trades do not use, or a file type that can hold trades. It
also looks for the account names in the settings file. A push to a public
repository cannot be taken back, and CI runs only after it.

## Run the checks

```bash
uv run ruff check
uv run ruff format --check
uv run pytest
```

The page's tests need [Node](https://nodejs.org) 22 or later. markdownlint runs
in CI only.

## Where things are

**Table:** The project's files

| What | Where |
| --- | --- |
| Matching fills and pairing legs, in Python | [src/options_journal/engine.py](src/options_journal/engine.py) |
| The same rules for the page's Refresh button, in JavaScript | [src/options_journal/web/engine.js](src/options_journal/web/engine.js) |
| The page | [src/options_journal/web/template.html](src/options_journal/web/template.html) |
| The build command | [src/options_journal/build.py](src/options_journal/build.py) |
| The made-up trades | [src/options_journal/sample.py](src/options_journal/sample.py) |
| The check for private data | [src/options_journal/leaks.py](src/options_journal/leaks.py) |
| Why it is built this way | [docs/design.md](docs/design.md) |

The [build board](https://l3a0.github.io/options-journal/) shows what is being
worked on and what comes next. The repository started from
[repo-template](https://github.com/l3a0/repo-template).
