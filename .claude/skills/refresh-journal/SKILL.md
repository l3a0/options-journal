---
name: refresh-journal
description: Back up the options journal's notes to its private bucket, add new trades and prices, and update its private page on claude.ai. Use when asked to refresh, update, rebuild or back up the trade journal, or when its Refresh button cannot see new trades.
---

# Refresh the journal

The page asks SnapTrade for recent days by itself in the Claude desktop app.
This does what the page cannot. It takes the whole history with any late
corrections, copies the page's notes to the private bucket, and updates the page
that other devices see.

Everything here is private. Never copy a reply, the notes, the built page or
`journal.db` into the repository, and never put a trade, a total, an account
name or an id, an AWS account or role, the bucket's name or the artifact's link
in a commit, an issue or a pull request. Run `uv run python -m
options_journal.leaks --text` on anything before posting it.

`~/.config/options-journal/config.json` names the accounts. The artifact's link
is in the same folder, in `artifact.txt`.

1. **Get each account's history.** Call `snaptrade_get_activities` for each
   account id with no `start_date`. The replies are several megabytes, so Claude
   Code saves each one to a file and gives its path.
2. **Get the open positions.** Call `snaptrade_get_option_positions` for each
   account, and write one file in the scratchpad with every position, copied
   exactly.

   ```json
   { "positions": [["Account A", "DEMO  270115P00200000", -2, 6.4, 280.0]] }
   ```

   Each row is the account's label, the 21-character ticker with its spaces,
   `units`, `price` and `average_purchase_price`.
3. **Get the page's notes.** Call `db_list` on the artifact's `notes` collection
   with `as_file`. When the reply gives a `nextCursor`, ask again and join the
   files. When it holds no documents, leave it out of step 4.
4. **Build.** Run `uv run options-journal` with every file from steps 1 to 3. It
   saves to the bucket and prints the page's path. When it refuses a file that
   lost entries, find out why before adding `--allow-fewer`.
5. **Check the page.** Run `node tests/js/totals.js` with the page's path. It
   opens the page as a browser would and prints the count and total of the
   trades closed in the settings' year, and each account's latest trade. When it
   fails or the numbers look wrong, stop.
6. **Update the page.** Call `get_artifact`. If its `read` value is not `owner`,
   stop and ask, because the page holds every trade. Copy the built page into the
   scratchpad and publish it as `index.html` with `publish_files`.
7. **Report** the trade count, the total and the latest trade date for each
   account, in the chat only.
