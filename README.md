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

1. `~/.config/options-journal/config.json` names the accounts, the year the
   page opens on, and the private bucket, described
   [below](#keep-the-data-in-a-private-bucket). Leave `storage` out to keep the
   data on one computer.

   ```json
   {
     "year": 2026,
     "accounts": [{ "id": "the SnapTrade account id", "label": "Account A" }],
     "storage": { "bucket": "the bucket's name", "profile": "options-journal" }
   }
   ```

   A label is part of every note's key, so renaming an account detaches the
   notes written under the old name.

2. `~/.local/share/options-journal/` holds `journal.db`, one SQLite file with
   the history, the positions and the notes, and the built page.

Pass the command whatever is new, in any order. It tells the files apart by
what they hold.

```bash
uv run options-journal history-a.json history-b.json positions.json notes.json
```

**Table:** The files the command reads

| File | What it holds |
| --- | --- |
| A history | A saved reply from SnapTrade's `snaptrade_get_activities` with no start date, one file for each account |
| Positions | Rows of label, option ticker, units, price and average cost, as in `{ "positions": [["Account A", "DEMO  270115P00200000", -2, 6.4, 280.0]] }` |
| Notes | A file from the page's Save notes button, or a listing of the page's database on claude.ai |

It writes `build/journal.html` in the data folder. The page works out the
trades when it opens. `node tests/js/totals.js <the page>` does the same and
prints the count and total of those closed in the settings' year. It needs
Node 22 or later. The built page holds every trade, so it is as private as the
data. With no files it rebuilds the page from what is stored. A history or a notes file that lacks something already stored, or
holds an older copy of a note, is refused unless `--allow-fewer` says it is right.

[The refresh skill](.claude/skills/refresh-journal/SKILL.md) has a Claude Code
session do all of this and update the page on claude.ai. Notes written on that
page reach `journal.db` and the bucket only when it runs, because a page cannot
write to either.

### On claude.ai

Published as a private artifact, the page keeps its notes in a database of its
own on claude.ai, so every device shows the same ones. In the Claude desktop
app it also asks SnapTrade for the last few days each time it opens. Anywhere
else it shows the trades it was built with. Opened as a plain file, it keeps
notes in that browser only.

The page needs three permissions when it is published: `db`, `downloads`, and
`snaptrade_get_activities` with `snaptrade_get_option_positions` on
`host:snaptrade`. Asking for recent days needs a
[SnapTrade server](https://github.com/l3a0/snaptrade-mcp-server) whose
`snaptrade_get_activities` takes a `start_date`.

### Keep the data in a private bucket

[infra/storage.yml](infra/storage.yml) creates a versioned S3 bucket, and a role
that can read and save the journal's one file and delete nothing.

```bash
aws cloudformation deploy --region us-east-1 --stack-name options-journal --template-file infra/storage.yml --capabilities CAPABILITY_IAM --parameter-overrides OwnerArn=ARN_OF_YOUR_USER
```

This prints the bucket's name and the role.

```bash
aws cloudformation describe-stacks --region us-east-1 --stack-name options-journal --query "Stacks[0].Outputs"
```

Add a profile for the role to `~/.aws/config`, and name the bucket and the
profile in the settings file. When the user belongs to another AWS account, that
account must also allow it to assume the role.

```ini
[profile options-journal]
role_arn = ROLE_ARN
source_profile = YOUR_PROFILE
region = us-east-1
```

Every build reads the bucket first, so another computer needs only the settings
and the profile. To go back to an earlier version, list the versions, download
one, and save it as the newest.

```bash
aws s3api list-object-versions --bucket BUCKET --prefix journal.db --profile options-journal
```

```bash
aws s3api get-object --bucket BUCKET --key journal.db --version-id VERSION ~/.local/share/options-journal/old.db --profile options-journal
```

```bash
aws s3api put-object --bucket BUCKET --key journal.db --body ~/.local/share/options-journal/old.db --profile options-journal
```

Notes live in the page once it is published, so an earlier version's notes have
to go back there too. This writes the stored ones to a file.

```bash
uv run options-journal --notes-out ~/.local/share/options-journal/notes.json
```

The page's Restore notes button reads that file and brings back notes that are
missing or cleared. Where both have a note it keeps the newer one, so copy a note
that was overwritten out of the file by hand.

## Before the first push from a clone

```bash
git config core.hooksPath .githooks
```

That turns on a check of what a push would publish. It stops an account id, an
option on a symbol the made-up trades do not use when it is written in a common
form, a file type that can hold trades, and the account names and ids in the
settings file, with the bucket's name. It cannot recognize every way of writing a trade, so read the
diff too. A push to a public repository cannot be taken back, and CI runs only
after it.

No hook sees text sent to an issue or a pull request, so check that by hand:

```bash
uv run python -m options_journal.leaks --text < body.md
```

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
| Matching fills and pairing legs | [src/options_journal/web/engine.js](src/options_journal/web/engine.js) |
| The page | [src/options_journal/web/template.html](src/options_journal/web/template.html) |
| The build command | [src/options_journal/build.py](src/options_journal/build.py) |
| The stored file and its bucket | [src/options_journal/store.py](src/options_journal/store.py) |
| The bucket and its role | [infra/storage.yml](infra/storage.yml) |
| The made-up trades | [src/options_journal/sample.py](src/options_journal/sample.py) |
| The check for private data | [src/options_journal/leaks.py](src/options_journal/leaks.py) |
| Why it is built this way | [docs/design.md](docs/design.md) |

The [build board](https://l3a0.github.io/options-journal/) shows what is being
worked on and what comes next. The repository started from
[repo-template](https://github.com/l3a0/repo-template).
