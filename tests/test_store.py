"""The journal's stored file, and its versions in a bucket that this pretends to be."""

import json
import os
import sqlite3
import sys

import pytest

from options_journal import build, sample
from options_journal.store import Store
from tests.test_build import ACCOUNTS, FILES, UNREADABLE, block, home, reply, run, save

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
    if (folder / "joined").exists():  # another computer saves right after this one reads
        shutil.copy(versions[-1], folder / f"v{{len(versions) + 1:03d}}")
elif args[:2] == ["s3api", "put-object"]:
    asked = flag("--if-match") if versions else flag("--if-none-match")
    if asked != (tag or "*"):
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
    [
        ("joined", "saved from somewhere else"),
        ("refuses", "AWS refused get-object: .*AccessDenied"),
    ],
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
    assert versions(bucket) == (["v001", "v002"] if trouble == "joined" else ["v001"])
    (bucket / trouble).unlink()
    assert run(home) == page


def test_a_file_that_cannot_make_a_page_is_not_saved_to_the_bucket(home, bucket):
    run(home, *FILES)
    reply(home / "b.txt", ACCOUNTS[1]["id"], [*sample.activities()["Account B"], UNREADABLE])
    with pytest.raises(SystemExit, match="cannot read"):
        run(home, "b.txt")
    assert versions(bucket) == ["v001"]


def test_without_the_aws_command_line_the_build_says_so(home, bucket, monkeypatch):
    monkeypatch.setenv("PATH", str(home))
    with pytest.raises(SystemExit, match="AWS command line is not installed"):
        run(home, *FILES)


def test_a_history_that_lost_rows_is_refused_unless_asked_for(home):
    page = run(home, *FILES)
    rows = sample.activities()["Account A"]
    reply(home / "a.txt", ACCOUNTS[0]["id"], rows[:-1])
    with pytest.raises(SystemExit, match="1 stored activities are missing"):
        run(home, "a.txt")
    # A new row must not hide the loss of an old one.
    reply(home / "a.txt", ACCOUNTS[0]["id"], [*rows[:-1], {**rows[-1], "id": "new"}])
    with pytest.raises(SystemExit, match="1 stored activities are missing"):
        run(home, "a.txt")
    reply(home / "a.txt", ACCOUNTS[0]["id"], rows[:-1])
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
    assert out.stat().st_mode & 0o777 == 0o600


REVIEW = {"type": "daily", "at": "2026-10-01"}


@pytest.mark.parametrize(
    ("later", "message"),
    [
        ({"entries": {"other": NOTE}}, "1 stored notes are missing"),
        ({"entries": {"key": {**NOTE, "ts": 0}}}, "1 stored notes are .* older"),
        ({"reviews": []}, "1 stored reviews are missing"),
        ({"entries": {"key": None, "other": NOTE}}, None),  # cleared on the page
        ({"entries": {"key": {**NOTE, "ts": 2}}}, None),
    ],
)
def test_notes_that_lost_some_are_refused(home, later, message):
    notes = {**NOTES, "reviews": [REVIEW]}
    save(home / "notes.json", notes)
    run(home, *FILES, "notes.json")
    save(home / "notes.json", notes | later)
    if message:
        with pytest.raises(SystemExit, match=message):
            run(home, "notes.json")
    else:
        run(home, "notes.json")
        # A null stored for a cleared note is not a note to lose.
        rest = {k: note for k, note in later["entries"].items() if note}
        save(home / "notes.json", {**notes, "entries": rest})
        run(home, "notes.json")


def test_a_note_with_no_time_can_be_saved_again_and_not_lost(home):
    save(home / "notes.json", {**NOTES, "entries": {"key": {"notes": "an old one"}}})
    run(home, *FILES, "notes.json")
    run(home, "notes.json")
    save(home / "notes.json", {**NOTES, "entries": {}})
    with pytest.raises(SystemExit, match="1 stored notes are missing"):
        run(home, "notes.json")


def test_a_journal_the_bucket_never_held_is_not_replaced(home, bucket):
    run(home, *FILES)
    settings = json.loads((home / "config.json").read_text())
    save(home / "config.json", sample.CONFIG)
    save(home / "notes.json", NOTES)
    run(home, *FILES, "notes.json", data="laptop")
    save(home / "config.json", settings)
    before = (home / "laptop" / "journal.db").read_bytes()
    with pytest.raises(SystemExit, match="holds changes the bucket does not"):
        run(home, data="laptop")
    assert (home / "laptop" / "journal.db").read_bytes() == before


def test_changes_made_while_the_bucket_was_off_are_not_replaced(home, bucket):
    settings = json.loads((home / "config.json").read_text())
    run(home, *FILES)
    save(home / "config.json", sample.CONFIG)
    save(home / "notes.json", NOTES)
    run(home, "notes.json")
    save(home / "config.json", settings)
    with pytest.raises(SystemExit, match="holds changes the bucket does not"):
        run(home)
    store = Store(home / "data" / "journal.db")
    assert store.notes() == NOTES["entries"]
    store.close()


def test_the_data_folder_is_closed_to_other_users(home):
    (home / "data").mkdir(mode=0o755)
    run(home, *FILES)
    assert (home / "data").stat().st_mode & 0o777 == 0o700


def test_the_pages_own_database_can_be_stored(home):
    # One document to a line, as claude.ai lists them.
    documents = {
        "2026-10": {"notes": {"key": NOTE, "cleared": None}},
        "2026-11": {"notes": {"other": NOTE}},
        "2026-12": {},
        "review-log": {"reviews": {"daily|x": REVIEW}, "stopPct": 40},
    }
    lines = [json.dumps({"notice": "data", "id": i, "data": d}) for i, d in documents.items()]
    (home / "listing.txt").write_text("\n".join(lines) + "\n", "utf-8")
    run(home, *FILES, "listing.txt")
    store = Store(home / "data" / "journal.db")
    assert store.notes() == {"key": NOTE, "cleared": None, "other": NOTE}
    assert store.backup()["reviews"] == [REVIEW]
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
