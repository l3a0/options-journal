"""The journal's stored file, and its versions in a bucket that this pretends to be."""

import json
import os
import sqlite3
import sys

import pytest

from options_journal import build, sample
from options_journal.store import Store
from tests.test_build import ACCOUNTS, FILES, block, home, reply, run, save

__all__ = ["home"]

# Stands in for `aws s3api`: a folder of numbered versions, with S3's rules on tags.
AWS = """#!{python}
import json, os, shutil, sys
from pathlib import Path
folder, args = Path({folder!r}), sys.argv[1:]
with open(folder / "calls", "a") as calls:
    calls.write(json.dumps(args) + "\\n")
flag = lambda name: args[args.index(name) + 1] if name in args else None
def fail(code):
    sys.exit(f"An error occurred ({{code}}) when calling the operation: refused")
if (folder / "refuses").exists():
    fail("AccessDenied")
versions = sorted(folder.glob("v*"))
tag = f'"{{versions[-1].name}}"' if versions else None
if args[:2] == ["s3api", "get-object"]:
    if not versions:
        fail("NoSuchKey")
    shutil.copy(versions[-1], args[args.index("--key") + 2])
    print(json.dumps({{"ETag": tag}}))
elif args[:2] == ["s3api", "put-object"]:
    asked = flag("--if-match") if versions else flag("--if-none-match")
    if (folder / "raced").exists() or asked != (tag or "*"):
        fail("PreconditionFailed")
    new = folder / f"v{{len(versions) + 1:03d}}"
    shutil.copy(flag("--body"), new)
    print(json.dumps({{"ETag": f'"{{new.name}}"', "VersionId": new.name}}))
else:
    fail("Unexpected")
"""
NOTE = {"notes": "sold too early", "ts": 1}
NOTES = {
    "kind": "options-trade-journal-backup",
    "entries": {"key": NOTE},
    "reviews": [],
    "stopPct": 60,
}


@pytest.fixture
def bucket(home, monkeypatch):
    """The home's settings name a bucket, and `aws` is the stand-in above."""
    folder = home / "bucket"
    folder.mkdir()
    program = home / "bin" / "aws"
    program.parent.mkdir()
    program.write_text(AWS.format(python=sys.executable, folder=str(folder)))
    program.chmod(0o755)
    monkeypatch.setenv("PATH", f"{program.parent}{os.pathsep}{os.environ['PATH']}")
    storage = {"bucket": "made-up", "profile": "journal"}
    save(home / "config.json", {**sample.CONFIG, "storage": storage})
    return folder


def versions(bucket):
    return sorted(p.name for p in bucket.glob("v*"))


def test_another_computer_builds_the_same_page_from_the_bucket(home, bucket):
    page = run(home, *FILES)
    assert run(home, data="elsewhere") == page
    assert versions(bucket) == ["v001"]
    for call in (bucket / "calls").read_text().splitlines():
        args = json.loads(call)
        assert args[args.index("--bucket") + 1] == "made-up"
        assert args[args.index("--profile") + 1] == "journal"


def test_the_bucket_wins_over_an_older_local_file(home, bucket):
    run(home, *FILES)
    save(home / "positions.json", {"positions": []})
    run(home, "positions.json", data="elsewhere")
    assert block(run(home), "seed-data")["live"] == []
    assert versions(bucket) == ["v001", "v002"]


def test_a_local_file_goes_up_to_an_empty_bucket(home, bucket):
    settings = json.loads((home / "config.json").read_text())
    save(home / "config.json", sample.CONFIG)
    page = run(home, *FILES)
    assert versions(bucket) == []
    save(home / "config.json", settings)
    assert run(home, "positions.json") == page
    assert versions(bucket) == ["v001"]


@pytest.mark.parametrize(
    ("trouble", "message"),
    [("raced", "saved from somewhere else"), ("refuses", "AWS refused get-object: .*AccessDenied")],
)
def test_a_save_the_bucket_refuses_changes_nothing(home, bucket, trouble, message):
    page = run(home, *FILES)
    stored = (home / "data" / "journal.db").read_bytes()
    save(home / "positions.json", {"positions": []})
    (bucket / trouble).touch()
    with pytest.raises(SystemExit, match=message):
        run(home, "positions.json")
    assert (home / "data" / "journal.db").read_bytes() == stored
    assert (home / "data" / "build" / "journal.html").read_text("utf-8") == page
    assert versions(bucket) == ["v001"]
    (bucket / trouble).unlink()
    assert run(home) == page


def test_without_the_aws_command_line_the_build_says_so(home, bucket, monkeypatch):
    monkeypatch.setenv("PATH", str(home))
    with pytest.raises(SystemExit, match="AWS command line is not installed"):
        run(home, *FILES)


def test_a_history_that_lost_rows_is_refused_unless_asked_for(home):
    page = run(home, *FILES)
    rows = sample.activities()["Account A"]
    reply(home / "a.txt", ACCOUNTS[0]["id"], rows[:-1])
    with pytest.raises(
        SystemExit, match=f"{len(rows)} activities are stored .* has {len(rows) - 1}"
    ):
        run(home, "a.txt")
    assert run(home) == page
    args = ["--config", str(home / "config.json"), "--data", str(home / "data")]
    build.main([str(home / "a.txt"), *args, "--today", sample.TODAY, "--allow-fewer"])
    assert run(home) != page


def test_notes_are_stored_whole_and_come_back_as_they_went_in(home):
    save(home / "notes.json", NOTES)
    page = run(home, *FILES, "notes.json")
    out = home / "out.json"
    args = ["--config", str(home / "config.json"), "--data", str(home / "data")]
    build.main([*args, "--today", sample.TODAY, "--notes-out", str(out)])
    assert json.loads(out.read_text()) == {**NOTES, "version": 1}
    assert "sold too early" not in page
    save(home / "notes.json", {**NOTES, "entries": {}})
    with pytest.raises(SystemExit, match="1 notes are stored and the new file has 0"):
        run(home, "notes.json")


def test_the_pages_own_database_can_be_stored(home):
    # One document to a line, as claude.ai lists them.
    documents = {
        "2026-10": {"notes": {"key": NOTE, "cleared": None}},
        "2026-11": {"notes": {"other": NOTE}},
        "review-log": {"reviews": [{"type": "daily", "at": "x"}], "stopPct": 40},
    }
    lines = [json.dumps({"notice": "data", "id": i, "data": d}) for i, d in documents.items()]
    (home / "listing.txt").write_text("\n".join(lines) + "\n", "utf-8")
    run(home, *FILES, "listing.txt")
    store = Store(home / "data" / "journal.db")
    assert store.notes() == {"key": NOTE, "cleared": None, "other": NOTE}
    assert store.backup()["reviews"] == documents["review-log"]["reviews"]
    assert store.backup()["stopPct"] == 40
    store.close()


def test_rows_keep_the_order_the_broker_gave_them(home):
    # Rows on one day are matched in the order they came, so sorting them changes the trades.
    run(home, *FILES)
    with sqlite3.connect(home / "data" / "journal.db") as db:
        query = "SELECT body FROM activities WHERE account_id = ? ORDER BY rowid"
        stored = [json.loads(b) for (b,) in db.execute(query, (ACCOUNTS[0]["id"],))]
    assert stored == sample.activities()["Account A"]


def test_a_file_that_is_not_a_journal_is_refused(home):
    (home / "data").mkdir()
    (home / "data" / "journal.db").write_text(
        "not a database, though long enough to be read as one"
    )
    with pytest.raises(SystemExit, match="not a database"):
        run(home, *FILES)
