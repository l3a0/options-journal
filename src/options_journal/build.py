"""Add new data to the stored journal, and build its page.

With no files it builds the page from what is stored. The page is one HTML file with the trades
inside it, so a page built from real data is as private as the data. It is written outside the
repository unless `--out` says otherwise.
"""

import argparse
import json
import math
import os
import re
import shutil
import sys
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from options_journal.store import KEY, NOTES_KIND, Bucket, Store, StoreError, refresh_from

WEB = Path(__file__).parent / "web"
CONFIG = Path.home() / ".config/options-journal/config.json"
DATA = Path.home() / ".local/share/options-journal"
STORAGE = {"bucket", "profile"}
COLORS = ("#2563eb", "#7c3aed", "#059669", "#d97706")
TICKER = re.compile(
    r"(?P<root>[A-Z][A-Z0-9]{0,5}) *(?P<expiry>\d{6})(?P<kind>[CP])(?P<strike>\d{8})"
)


class BuildError(Exception):
    """The inputs cannot make a page. The message says which one and why."""


def read_config(path):
    """The page's settings, and where its data is stored. See README.md for the file's shape."""
    config = _read(path)
    accounts = config.get("accounts") if isinstance(config, dict) else None
    if not accounts or not all(a.get("id") and a.get("label") for a in accounts):
        raise BuildError(f"{path}: needs an accounts list, each with an id and a label")
    for field in ("id", "label"):
        if len({a[field] for a in accounts}) != len(accounts):
            raise BuildError(f"{path}: two accounts share one {field}")
    if not re.fullmatch(r"\d{4}", str(config.get("year", ""))):
        raise BuildError(f"{path}: needs a four-digit year")
    storage = config.get("storage")
    if storage is not None and (not isinstance(storage, dict) or set(storage) != STORAGE):
        raise BuildError(f"{path}: storage needs a bucket and a profile, and nothing else")
    return {
        "year": str(config["year"]),
        "accounts": [{"color": COLORS[i % len(COLORS)], **a} for i, a in enumerate(accounts)],
    }, storage


def add_file(store, path, accounts, *, allow_fewer=False):
    """Store what one saved reply or notes file holds, told apart by its shape."""
    saved = date.fromtimestamp(path.stat().st_mtime).isoformat() if path.exists() else None
    content = _page_notes(path) or _unwrap(_read(path), path)
    if not isinstance(content, dict):
        content = {}
    if isinstance(content.get("activities"), list):
        if content.get("account_id") not in {a["id"] for a in accounts}:
            raise BuildError(f"{path}: its account is not in the settings")
        if content.get("start_date"):
            raise BuildError(f"{path}: starts part way, and only a whole history can be stored")
        store.replace_activities(
            content["account_id"], content["activities"], saved, allow_fewer=allow_fewer
        )
    elif isinstance(content.get("positions"), list):
        price_positions(content["positions"], {a["label"] for a in accounts}, path)
        store.set_state("positions", {"rows": content["positions"], "saved": saved})
    elif content.get("kind") == NOTES_KIND and isinstance(content.get("entries"), dict):
        store.replace_notes(content, allow_fewer=allow_fewer)
    else:
        raise BuildError(f"{path}: not a saved history, a positions list or saved notes")


def _page_notes(path):
    """The page's database as saved notes, when `path` lists its documents one to a line.

    A cleared note is null there and stays null here, so clearing one is not a loss.
    """
    try:
        lines = [json.loads(line) for line in path.read_text("utf-8").splitlines()]
        found = {line["id"]: line["data"] for line in lines}
    except (OSError, ValueError, TypeError, KeyError):
        return None  # another kind of file, or one the caller will report
    log = found.pop("review-log", {})
    # A month is empty when the page created it and then lost its connection.
    months = [d.get("notes", {}) for d in found.values()]
    if not lines or not all(isinstance(notes, dict) for notes in months):
        return None
    entries = {key: note for notes in months for key, note in notes.items()}
    reviews = sorted((log.pop("reviews", None) or {}).values(), key=lambda r: r["at"])
    return {"kind": NOTES_KIND, "entries": entries, "reviews": reviews} | log


def read_store(store, accounts):
    """Each account's activities by label, the priced positions, and the oldest day among them."""
    activities = {a["label"]: store.activities(a["id"]) for a in accounts}
    # Accounts are named by their place in the settings file, because their names are private.
    missing = [str(n) for n, rows in enumerate(activities.values(), 1) if rows is None]
    if missing:
        raise BuildError(f"no stored activities for account {', '.join(missing)} in the settings")
    held = store.state("positions") or {"rows": [], "saved": None}
    live = price_positions(held["rows"], {a["label"] for a in accounts}, "the stored positions")
    days = [store.state(f"saved:{a['id']}") for a in accounts] + [held["saved"]]
    # The page is only as fresh as the oldest thing it was built from.
    return activities, live, min(filter(None, days))


def price_positions(rows, labels, path):
    """Add each `[label, ticker, units, price, cost]` row's contract terms and open profit."""
    live = []
    for number, row in enumerate(rows, 1):
        # The message names the row by number, because the row itself is private.
        if not isinstance(row, list) or len(row) != 5 or row[0] not in labels:
            raise BuildError(
                f"{path}: position {number} is not [label, ticker, units, price, cost]"
            )
        label, ticker, units, price, average = row
        match = TICKER.fullmatch(str(ticker))
        if match is None:
            raise BuildError(f"{path}: position {number} has no option ticker")
        if not all(_number(value) for value in (units, price, average)):
            raise BuildError(f"{path}: position {number} needs numbers for units, price and cost")
        expiry = match["expiry"]
        live.append(
            {
                "account": label,
                "ticker": ticker,
                "underlying": match["root"],
                "expiry": f"20{expiry[:2]}-{expiry[2:4]}-{expiry[4:]}",
                "kind": "CALL" if match["kind"] == "C" else "PUT",
                "strike": int(match["strike"]) / 1000,
                "units": units,
                "price": price,
                "avg": average,
                "pl": round((price * 100 - average) * units, 2),
            }
        )
    return live


def make_snapshot(activities, live, *, saved):
    """The history the page builds its trades from, and the open positions with their prices.

    `saved` is the day the data is from.
    """
    history = {}
    for number, (label, rows) in enumerate(activities.items(), 1):
        try:
            history[label] = {
                "from": refresh_from(rows),
                "rows": [_slim(r) for r in rows if _used(r)],
            }
        except (AttributeError, KeyError, TypeError, ValueError):
            # The original message would quote the row, and the row is private.
            message = f"account {number} in the settings has an activity this cannot read"
            raise BuildError(message) from None
    return {"live": live, "history": history, "snapshot_asof": saved}


def _used(row):
    return bool(row.get("option_symbol") and row.get("trade_date"))


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _day(text):
    if date.fromisoformat(text).isoformat() != text:
        raise ValueError


def _slim(row):
    """The parts of an activity the page's engine reads, which are about a tenth of it.

    It raises on a value the engine could take for something else, such as a word for a zero, so
    numbers must be JSON numbers. A row marked as an option trade or typed OPTION needs a whole
    contract, and any other, such as a transfer, does not.
    """
    symbol, kind, op = row["option_symbol"], row.get("type"), row.get("option_type")
    _day(row["trade_date"][:10])
    readable = all(
        row.get(k) in (None, "") or _number(row[k]) for k in ("units", "amount", "price")
    )
    readable = readable and all(isinstance(word, str | None) for word in (kind, op))
    if readable and (op or (kind or "").startswith("OPTION")):
        _day(symbol["expiration_date"])
        readable = (
            _number(symbol["strike_price"])
            and symbol["option_type"] in {"CALL", "PUT"}
            and isinstance(symbol["ticker"], str)
            and symbol["ticker"]
        )
    if not readable:
        raise ValueError
    contract = ("ticker", "strike_price", "expiration_date", "option_type")
    underlying = {"symbol": (symbol.get("underlying_symbol") or {}).get("symbol")}
    fill = ("id", "trade_date", "type", "option_type", "units", "amount", "price")
    return {k: row.get(k) for k in fill} | {
        "option_symbol": {k: symbol.get(k) for k in contract} | {"underlying_symbol": underlying}
    }


def render(config, snapshot):
    """Fill the template. Every marker must be there once, or the page would ship broken."""
    page = (WEB / "template.html").read_text("utf-8")
    parts = {
        "/*__ENGINE__*/": (WEB / "engine.js").read_text("utf-8"),
        "/*__CONFIG__*/": _embed(config),
        "/*__SEED__*/": _embed(snapshot),
    }
    for marker in parts:
        if page.count(marker) != 1:
            raise BuildError(f"template.html: {marker} must appear exactly once")
    return re.sub("|".join(map(re.escape, parts)), lambda m: parts[m[0]], page)


def _unwrap(reply, path):
    """A saved tool reply is the JSON itself, or `{"result": "<JSON text>"}` around it."""
    while isinstance(reply, dict) and isinstance(reply.get("result"), str):
        try:
            reply = json.loads(reply["result"])
        except ValueError:
            raise BuildError(f"{path}: the saved reply is not JSON inside") from None
    return reply


def _embed(value):
    try:
        text = json.dumps(value, separators=(",", ":"), allow_nan=False)
    except ValueError:  # a page holding NaN or Infinity would not open
        raise BuildError("the data holds a number that is not finite") from None
    # A "</script>" inside a string would end the block it sits in.
    return text.replace("<", "\\u003c")


def _read(path):
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError) as error:
        raise BuildError(f"{path}: {error}") from error


def update(config, storage, args):
    """Add `args.files` to the stored journal, and return its page.

    The work happens on a copy, so files that cannot make a page change nothing that is stored.
    """
    bucket = Bucket(**storage) if storage else None
    args.data.mkdir(parents=True, exist_ok=True)
    args.data.chmod(0o700)
    kept = args.data / KEY
    with TemporaryDirectory(dir=args.data) as folder:
        work = Path(folder) / KEY
        tag = bucket.fetch(work) if bucket else None
        if tag is None and kept.exists():
            shutil.copy(kept, work)
        elif tag and kept.exists() and not _in_bucket(kept):
            raise StoreError(f"{kept} holds changes the bucket does not. Move it away first")
        store = Store(work)
        try:
            for path in args.files:
                add_file(store, path, config["accounts"], allow_fewer=args.allow_fewer)
            activities, live, saved = read_store(store, config["accounts"])
            notes = store.backup()
            if args.files:
                store.set_state("in bucket", bool(bucket))
        finally:
            store.close()
        snapshot = make_snapshot(activities, live, saved=saved)
        page = render(config, snapshot)
        if bucket and args.files:
            bucket.save(work, tag)
        os.replace(work, kept)
    if args.notes_out:
        args.notes_out.touch(0o600)
        args.notes_out.write_text(json.dumps(notes), "utf-8")
    return page, snapshot


def _in_bucket(path):
    store = Store(path)
    try:
        return store.state("in bucket")
    finally:
        store.close()


def main(argv=None):
    parser = argparse.ArgumentParser(prog="options-journal", description=__doc__)
    parser.add_argument("files", nargs="*", type=Path, help="saved replies or notes to add")
    parser.add_argument("--sample", action="store_true", help="use the made-up trades")
    parser.add_argument("--allow-fewer", action="store_true", help="accept a file that lost rows")
    parser.add_argument("--notes-out", type=Path, help="also write the stored notes to this file")
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--out", type=Path, help="default: DATA/build/journal.html")
    args = parser.parse_args(argv)
    try:
        if args.sample:
            from options_journal import sample

            config, out = sample.CONFIG, args.out or Path("build/sample.html")
            snapshot = make_snapshot(sample.activities(), sample.live(), saved=sample.TODAY)
            page = render(config, snapshot)
        else:
            config, storage = read_config(args.config)
            page, snapshot = update(config, storage, args)
            out = args.out or args.data / "build/journal.html"
    except (BuildError, StoreError) as error:
        sys.exit(f"options-journal: {error}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, "utf-8")
    days = [r["trade_date"][:10] for h in snapshot["history"].values() for r in h["rows"]]
    print(f"{len(days)} option entries, the latest from {max(days, default='no day')}")
    print(out)


if __name__ == "__main__":
    main()
