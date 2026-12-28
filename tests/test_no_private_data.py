"""No private trade data in the repository, and proof that the check would see some."""

import json
import subprocess
from pathlib import Path

import pytest

from options_journal import leaks

ROOT = Path(__file__).resolve().parents[1]
REAL = "ZZ" + "ZZ"  # stands for a real symbol, split so this file passes its own check


def tracked_files():
    listed = subprocess.run(
        ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    return [name for name in listed.stdout.decode().split("\0") if (ROOT / name).is_file()]


def test_no_file_holds_private_data():
    names = tracked_files()
    assert "src/options_journal/web/template.html" in names
    assert [x for name in names for x in leaks.check_file(name, (ROOT / name).read_bytes())] == []


@pytest.mark.parametrize(
    "text",
    [
        f"{REAL}  260417C00220000",
        f"{REAL} 220/230C 04-17",
        f"{REAL} 220P",
        f"{REAL} 2026-04-17 C 220",
        "1234abcd-" + "12ab-34cd-56ef-1234567890ab",
        "/Users" + "/someone/trades",
        "AKIA" + "ABCDEFGHIJKLMNOP",
        "arn:aws:iam::" + "123456789012:role/x",
    ],
)
def test_private_shapes_are_seen_and_not_repeated(text):
    (found,) = leaks.leaks_in(f"first line\n{text}")
    assert found.startswith("line 2: ")
    assert REAL not in found


def test_real_account_names_are_seen(tmp_path):
    config = tmp_path / "config.json"
    config.write_text(json.dumps({"accounts": [{"id": "abc", "label": "My Broker"}]}), "utf-8")
    words = leaks.private_words(config)
    assert leaks.leaks_in("sold in My Broker today", words) == ["line 1: an account name or id"]


@pytest.mark.parametrize(
    "name", ["seed.json", "docs/page.png", "trades.csv", "journal.html", "journal.sqlite"]
)
def test_a_file_that_can_hold_trades_is_refused(name):
    assert leaks.check_file(name, b"")


def test_a_push_is_checked_commit_by_commit(tmp_path):
    def git(*args):
        who = ["-c", "user.name=t", "-c", "user.email=t@example.com"]
        ran = subprocess.run(
            ["git", *who, *args], cwd=tmp_path, capture_output=True, check=True, text=True
        )
        return ran.stdout.strip()

    def commit(text, message):
        (tmp_path / "notes.md").write_text(text, "utf-8")
        git("add", "-A")
        git("commit", "-q", "-m", message)
        return git("rev-parse", "HEAD")

    git("init", "-q")
    published = commit("fine", "start")
    git("update-ref", "refs/remotes/origin/main", published)
    leaked = commit(f"{REAL} 220P", "add a trade")
    commit("fine again", "take it out")
    head = commit("still fine", f"close {REAL} 220P")

    update = f"refs/heads/x {head} refs/heads/x {'0' * 40}"
    found = leaks.check_push([update], (), repo=tmp_path)
    assert [line.split(": ")[0] for line in found] == [
        f"{head[:9]} message line 1",
        f"{leaked[:9]} notes.md line 1",
    ]
    assert leaks.check_push([f"x {published} x {'0' * 40}"], (), repo=tmp_path) == []
    assert leaks.check_push([f"(delete) {'0' * 40} x {head}"], (), repo=tmp_path) == []
