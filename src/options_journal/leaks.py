"""Refuse a push that would publish private trade data.

This repository is public, so a push is the moment data leaks, and CI runs only after it.
`.githooks/pre-push` runs this on every commit about to leave the machine, including one that a
later commit undoes. `tests/test_no_private_data.py` runs the same rules on the files as they
stand, which is what CI can still catch. `--text` checks text meant for an issue or a pull
request, which no hook sees.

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

DAY = (
    r"(?:\d{4}-\d\d-\d\d|\d{1,2}[-/]\d{1,2}(?:[-/]\d{2,4})?|\d{1,2}\s?[A-Za-z]{3}\s?'?\d{2,4}"
    r"|[A-Z][A-Za-z]{2,8}\s+\d{1,2}(?:,?\s+(?:'\d{2}|\d{4})(?=\s))?)"
)
KIND = r"(?:calls?|puts?|CALLS?|PUTS?|Calls?|Puts?)\b"
STRIKE = r"\$?\d+(?:\.\d+)?(?:/\d+(?:\.\d+)?)?"
# An option on a symbol the sample does not use, as a broker, this project or a person writes
# one. `\s` rather than a space, because prose wraps. thinkorswim puts the contract's 100 shares
# ahead of the date.
CONTRACTS = (
    re.compile(r"\b([A-Z][A-Z0-9]{0,5})\s*\d{6}[CP]\d+\b"),
    re.compile(
        rf"\b([A-Z]{{1,6}})\s+(?:100\s+(?:\(\w+\)\s+)?)?(?:{DAY}\s+)?"
        rf"{STRIKE}(?:[CPcp]\b|\s*{KIND}|\s+[CP]\b)"
    ),
    re.compile(rf"\b([A-Z]{{1,6}})\s+{DAY}\s+(?:[CP]\b|{KIND})"),
    re.compile(r"""\b(?:underlying|symbol|market)["']?\s*[:=]\s*["']([A-Z]{1,6})\b"""),
)
SHAPES = {
    "an account id": re.compile(
        r"\b(?!00000000-)[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b", re.I
    ),
    # A web address can hold `/home/`, so those two count only where a path starts.
    "a path on someone's machine": re.compile(
        r"/Users/[\w.-]+|(?<![\w.])/(?:home|sessions)/[\w.-]+"
    ),
    "an AWS key": re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "an AWS account number": re.compile(r"\barn:aws[\w-]*:[\w-]*:[\w-]*:\d{12}\b"),
}
# Text the project writes by hand. Everything else, such as a picture of the page, a built page or
# a saved reply, can hold trades, so it needs a line here before it can be published.
FILES = re.compile(
    r".*\.(?:py|js|md|sh|toml|yml|jsonc)"
    r"|\.github/.*\.json"
    r"|src/options_journal/web/template\.html"
    r"|(?:.*/)?(?:\.gitignore|\.python-version|uv\.lock|pre-push|LICENSE)"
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
        # An underscore joins words in code and file names, so it does not hide a name.
        parts = r"[\s_-]*".join(map(re.escape, re.split(r"[\s_-]+", word)))
        pattern = re.compile(rf"(?<![^\W_]){parts}(?![^\W_])", re.I)
        found += [(m.start(), "an account name or id") for m in pattern.finditer(text)]
    lines = {(text.count("\n", 0, at) + 1, what) for at, what in found}
    return [f"line {line}: {what}" for line, what in sorted(lines)]


def name_leaks(name, private_words=()):
    """Whether a file's, branch's or tag's name looks private, with its separators as spaces."""
    return any(leaks_in(n, private_words) for n in (name, re.sub(r"[-_/.]", " ", name)))


def check_file(path, content, private_words=()):
    if name_leaks(path, private_words):
        return ["a file's name looks private"]
    if not FILES.fullmatch(path):
        return [f"{path}: this kind of file can hold trades, see FILES in leaks.py"]
    try:
        text = content.decode("utf-8")
    except UnicodeDecodeError:
        return [f"{path}: not UTF-8 text, so it cannot be checked"]
    return [f"{path} {leak}" for leak in leaks_in(text, private_words)]


def private_words(config):
    """The real account names and ids, and the bucket, from the settings that stay off GitHub."""
    settings = json.loads(config.read_text("utf-8"))
    words = {str(a[field]) for a in settings["accounts"] for field in ("id", "label")}
    words |= {settings["storage"]["bucket"]} if "storage" in settings else set()
    return words - {a[field] for a in SAMPLE["accounts"] for field in ("id", "label")}


def check_push(updates, words, *, url, repo="."):
    """Everything the push would publish that the repository at `url` does not have yet.

    `updates` are the lines git gives the hook: local ref, local commit, remote ref, remote
    commit. The remote is asked what it has, because this clone's record of it can be older than
    a cleanup there, or be about another address.
    """

    def git(*args, **more):
        ran = subprocess.run(["git", "-C", repo, *args], capture_output=True, check=True, **more)
        return ran.stdout

    def text(*args):
        return git(*args).decode("utf-8", "replace")

    theirs = [line.split() for line in text("ls-remote", url).splitlines()]
    asked = "".join(f"{commit}\n" for commit, _ in theirs).encode()
    known = git("cat-file", "--batch-check=%(objectname)", input=asked).decode().splitlines()
    published = [f"^{line}" for line in known if not line.endswith("missing")]
    # Only a branch counts, because GitHub also lists a merge of each pull request, which a fetch
    # never brings.
    behind = any(
        line.endswith("missing") and ref.startswith("refs/heads/")
        for line, (_, ref) in zip(known, theirs, strict=True)
    )
    found, checked = [], set()
    for update in updates:
        _, local, remote_ref, _ = update.rsplit(" ", 3)
        if not local.strip("0"):  # the push deletes a branch
            continue
        if name_leaks(remote_ref, words):
            found.append("the name of a branch or tag looks private")
        while text("cat-file", "-t", local).strip() == "tag":
            found += [
                f"tag message {leak}" for leak in leaks_in(text("cat-file", "-p", local), words)
            ]
            local = text("cat-file", "-p", local).split()[1]  # what this one tag points at
        if text("cat-file", "-t", local).strip() != "commit":
            found.append(f"{local[:9]} is not a commit, so it cannot be checked")
            continue
        for commit in text("rev-list", local, *published).split():
            if commit in checked:
                continue
            checked.add(commit)
            message = text("log", "-1", "--format=%B%n%an %ae %cn %ce", commit)
            found += [f"{commit[:9]} message {leak}" for leak in leaks_in(message, words)]
            tree = ["diff-tree", "-r", "-m", "--root", "--no-commit-id", "--name-only"]
            names = text(*tree, "--diff-filter=d", "-z", commit).split("\0")
            for name in sorted(set(filter(None, names))):
                content = git("show", f"{commit}:{name}")
                found += [f"{commit[:9]} {leak}" for leak in check_file(name, content, words)]
    if found and behind:
        found.append("the remote has commits this clone lacks, so run git fetch and try again")
    return found


def main(argv=None):
    parser = argparse.ArgumentParser(description="Check what a push would publish.")
    parser.add_argument("remote", nargs="?", help="the remote's name, which is not used")
    parser.add_argument("url", nargs="?", help="the remote's address, which git gives the hook")
    parser.add_argument("--text", action="store_true", help="check the text on standard input")
    parser.add_argument("--config", type=Path, default=CONFIG)
    args = parser.parse_args(argv)
    words = ()
    if args.config.exists():
        words = private_words(args.config)
    else:
        print(f"{args.config} is missing, so real account names go unchecked", file=sys.stderr)
    given = sys.stdin.read()
    if args.text:
        found = leaks_in(given, words)
    else:
        try:
            found = check_push(given.splitlines(), words, url=args.url)
        except subprocess.CalledProcessError as error:
            sys.exit(f"Stopped, because git could not say what is public: {error.stderr.decode()}")
    if found:
        sys.exit("Stopped, because this would publish:\n  " + "\n  ".join(found))


if __name__ == "__main__":
    main()
