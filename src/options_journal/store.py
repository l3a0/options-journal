"""The journal's one SQLite file, and the private bucket that keeps every version of it.

The file holds each account's activities, the open positions, the notes and the review log. The
bucket's copy is the one that counts. A build reads it first, and a save replaces it only if
nobody else saved in between. See docs/design.md, "How the data is stored".
"""

import json
import sqlite3
import subprocess
from datetime import date, timedelta

KEY = "journal.db"
NOTES_KIND = "options-trade-journal-backup"
# A refresh asks again for this many days before the newest activity, for late corrections.
OVERLAP = timedelta(days=7)
SCHEMA = """
CREATE TABLE IF NOT EXISTS activities (account_id TEXT NOT NULL, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS notes (key TEXT PRIMARY KEY, body TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS state (name TEXT PRIMARY KEY, body TEXT NOT NULL);
"""


class StoreError(Exception):
    """The stored file cannot be read or saved. The message says why, and quotes no trade."""


class Store:
    """What the journal has saved, in the file at `path`."""

    def __init__(self, path):
        self.db = sqlite3.connect(path)
        try:
            self.db.executescript(SCHEMA)
        except sqlite3.DatabaseError as error:
            self.db.close()
            raise StoreError(f"{path}: {error}") from None

    def close(self):
        self.db.commit()
        self.db.close()

    def activities(self, account_id):
        """The account's activities in the order the broker's reply gave them, or None."""
        query = "SELECT body FROM activities WHERE account_id = ? ORDER BY rowid"
        rows = [json.loads(body) for (body,) in self.db.execute(query, (account_id,))]
        return rows if rows or self.state(f"saved:{account_id}") else None

    def replace_activities(self, account_id, rows, saved, *, allow_fewer=False):
        """Take a whole history in place of the stored one, unless it has lost some of it."""
        has = {row.get("id") for row in rows}
        lost = [r for r in self.activities(account_id) or [] if r.get("id") not in has]
        _refuse_loss("activities", lost, allow_fewer)
        self.db.execute("DELETE FROM activities WHERE account_id = ?", (account_id,))
        self.db.executemany(
            "INSERT INTO activities VALUES (?, ?)", [(account_id, json.dumps(r)) for r in rows]
        )
        self.set_state(f"saved:{account_id}", saved)

    def notes(self):
        return {k: json.loads(b) for k, b in self.db.execute("SELECT key, body FROM notes")}

    def replace_notes(self, backup, *, allow_fewer=False):
        """Take the page's notes, review log and stop setting in place of the stored ones."""
        notes, reviews = backup["entries"], backup.get("reviews") or []
        # A note cleared on the page arrives as null, and a null stored here is no loss.
        lost = [k for k, note in self.notes().items() if note and _older(notes.get(k, {}), note)]
        _refuse_loss("notes", lost, allow_fewer)
        kept = (self.state("page") or {}).get("reviews") or []
        _refuse_loss("reviews", [r for r in kept if r not in reviews], allow_fewer)
        self.db.execute("DELETE FROM notes")
        self.db.executemany(
            "INSERT INTO notes VALUES (?, ?)", [(k, json.dumps(n)) for k, n in notes.items()]
        )
        self.set_state("page", {k: backup[k] for k in ("reviews", "stopPct") if k in backup})

    def backup(self):
        """The notes in the shape the page's Save notes button writes and Restore notes reads."""
        page = self.state("page") or {}
        return {"kind": NOTES_KIND, "version": 1, "entries": self.notes(), **page}

    def state(self, name):
        row = self.db.execute("SELECT body FROM state WHERE name = ?", (name,)).fetchone()
        return json.loads(row[0]) if row else None

    def set_state(self, name, value):
        self.db.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (name, json.dumps(value)))


def refresh_from(rows):
    """The first day a refresh must ask for, or None when it needs the whole history."""
    days = [r["trade_date"][:10] for r in rows if r.get("trade_date")]
    return (date.fromisoformat(max(days)) - OVERLAP).isoformat() if days else None


def _older(new, stored):
    return new is not None and (not new or new.get("ts", 0) < stored.get("ts", 0))


def _refuse_loss(what, lost, allow_fewer):
    if lost and not allow_fewer:
        raise StoreError(
            f"{len(lost)} stored {what} are missing from the new file, or older in it. "
            "If that is right, pass this file on its own with --allow-fewer."
        )


class Bucket:
    """The stored file's versions in S3, reached through the AWS command line."""

    def __init__(self, bucket, profile):
        self.where = ["--bucket", bucket, "--key", KEY]
        self.profile = profile

    def fetch(self, path):
        """Write the newest version to `path` and return its tag, or None when there is none."""
        reply = self._run("get-object", *self.where, str(path), missing="NoSuchKey")
        return reply and reply["ETag"]

    def save(self, path, tag):
        """Add `path` as the newest version, if the newest is still the one tagged `tag`."""
        unchanged = ["--if-match", tag] if tag else ["--if-none-match", "*"]
        put = self._run(
            "put-object", *self.where, "--body", str(path), *unchanged, missing="PreconditionFailed"
        )
        if put is None:
            raise StoreError("the stored journal was saved from somewhere else. Run this again")
        return put["VersionId"]

    def _run(self, *command, missing):
        """The command's reply, or None when AWS answers with the error named `missing`."""
        args = ["aws", "s3api", *command, "--profile", self.profile, "--output", "json"]
        try:
            ran = subprocess.run(args, capture_output=True, text=True, check=False)
        except FileNotFoundError:
            raise StoreError("the AWS command line is not installed") from None
        if ran.returncode == 0:
            return json.loads(ran.stdout)
        if f"({missing})" in ran.stderr:
            return None
        raise StoreError(f"AWS refused {command[0]}: {ran.stderr.strip()}")
