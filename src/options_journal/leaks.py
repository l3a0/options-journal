"""Refuse a push that would publish private trade data.

This repository is public, so a push is the moment data leaks, and CI runs only after it.
`.githooks/pre-push` runs this on every commit about to leave the machine, including one that a
later commit undoes. `tests/test_no_private_data.py` runs the same rules on the files as they
stand, which is what CI can still catch.

The rules look for the shapes real data has. They cannot know that a bare number or a sentence
came from a real trade, so they narrow the risk rather than end it.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

from options_journal.build import CONFIG
from options_journal.sample import CONFIG as SAMPLE
from options_journal.sample import SYMBOLS

# An option on a symbol the sample does not use, in the three ways this project writes one.
CONTRACTS = (
    re.compile(r"\b([A-Z]{1,6}) *\d{6}[CP]\d{8}\b"),
    re.compile(r"\b([A-Z]{1,6}) \d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?[CP]\b"),
    re.compile(r"\b([A-Z]{1,6}) \d{4}-\d\d-\d\d [CP] \d"),
)
SHAPES = {
    "an account id": re.compile(
        r"\b(?!00000000-)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I
    ),
    "a path on someone's machine": re.compile(r"/(?:Users|home|sessions)/[\w.-]+"),
    "an AWS key": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "an AWS account number": re.compile(r"\barn:aws[\w-]*:[\w-]*:[\w-]*:\d{12}\b"),
}
# Text the project writes by hand. Everything else, such as a picture of the page, a built page or
# a saved reply, can hold trades, so it needs a line here before it can be published.
FILES = re.compile(
    r".*\.(?:py|js|md|sh|toml|yml|jsonc)"
    r"|\.github/.*\.json"
    r"|src/options_journal/web/template\.html"
    r"|(?:.*/)?(?:\.gitignore|\.python-version|uv\.lock|pre-push)"
)


def leaks_in(text, private_words=()):
    """What in this text looks private, described without repeating it."""
    found = [
        (match.start(), "an option on a symbol the sample does not use")
        for pattern in CONTRACTS
        for match in pattern.finditer(text)
        if match[1] not in SYMBOLS
    ]
    found += [(m.start(), what) for what, p in SHAPES.items() for m in p.finditer(text)]
    for word in private_words:
        found += [(m.start(), "an account name or id") for m in re.finditer(re.escape(word), text)]
    return [f"line {text.count(chr(10), 0, at) + 1}: {what}" for at, what in sorted(found)]


def check_file(path, content, private_words=()):
    if not FILES.fullmatch(path):
        return [f"{path}: this kind of file can hold trades, see FILES in leaks.py"]
    return [
        f"{path} {leak}" for leak in leaks_in(content.decode("utf-8", "replace"), private_words)
    ]


def private_words(config):
    """The real account names and ids, from the settings file that stays off GitHub."""
    accounts = json.loads(config.read_text("utf-8"))["accounts"]
    words = {str(a[field]) for a in accounts for field in ("id", "label")}
    return words - {a[field] for a in SAMPLE["accounts"] for field in ("id", "label")}


def check_push(updates, words, repo="."):
    """Every commit the push would publish: its message, and each file it adds or changes."""

    def git(*args):
        return subprocess.run(["git", "-C", repo, *args], capture_output=True, check=True).stdout

    found = []
    for update in updates:
        _, local, _, _ = update.split()
        if not local.strip("0"):  # the push deletes a branch
            continue
        for commit in git("rev-list", local, "--not", "--remotes").decode().split():
            message = git("log", "-1", "--format=%B", commit).decode("utf-8", "replace")
            found += [f"{commit[:9]} message {leak}" for leak in leaks_in(message, words)]
            tree = ["diff-tree", "-r", "-m", "--root", "--no-commit-id", "--name-only"]
            names = git(*tree, "--diff-filter=d", "-z", commit).decode().split("\0")
            for name in sorted(set(filter(None, names))):
                content = git("show", f"{commit}:{name}")
                found += [f"{commit[:9]} {leak}" for leak in check_file(name, content, words)]
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check the commits a push would publish.")
    parser.add_argument("--config", type=Path, default=CONFIG)
    args = parser.parse_args(argv)
    words = ()
    if args.config.exists():
        words = private_words(args.config)
    else:
        print(f"{args.config} is missing, so real account names go unchecked", file=sys.stderr)
    found = check_push(sys.stdin.read().splitlines(), words)
    if found:
        sys.exit("Push stopped, because it would publish:\n  " + "\n  ".join(found))


if __name__ == "__main__":
    main()
