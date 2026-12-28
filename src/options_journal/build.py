"""Build the journal page from saved SnapTrade replies.

The page is one HTML file with the trades inside it, so a page built from real data is as
private as the data. It is written outside the repository unless `--out` says otherwise.
"""

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

from options_journal.engine import build_trades

WEB = Path(__file__).parent / "web"
CONFIG = Path.home() / ".config/options-journal/config.json"
DATA = Path.home() / ".local/share/options-journal"
COLORS = ("#2563eb", "#7c3aed", "#059669", "#d97706")
TICKER = re.compile(r"(?P<root>[A-Z]{1,6}) *(?P<expiry>\d{6})(?P<kind>[CP])(?P<strike>\d{8})")


class BuildError(Exception):
    """The inputs cannot make a page. The message says which one and why."""


def read_config(path):
    """The accounts and the first year to show. See README.md for the file's shape."""
    config = _read(path)
    accounts = config.get("accounts") if isinstance(config, dict) else None
    if not accounts or not all(a.get("id") and a.get("label") for a in accounts):
        raise BuildError(f"{path}: needs an accounts list, each with an id and a label")
    for field in ("id", "label"):
        if len({a[field] for a in accounts}) != len(accounts):
            raise BuildError(f"{path}: two accounts share one {field}")
    if not re.fullmatch(r"\d{4}", str(config.get("year", ""))):
        raise BuildError(f"{path}: needs a four-digit year")
    return {
        "year": str(config["year"]),
        "accounts": [{"color": COLORS[i % len(COLORS)], **a} for i, a in enumerate(accounts)],
    }


def read_activities(folder, accounts):
    """Each account's activities by label, from its newest saved reply."""
    ids = {a["id"]: a["label"] for a in accounts}
    found = {}
    for path in sorted(folder.glob("*"), key=lambda p: p.stat().st_mtime):
        if path.suffix not in (".json", ".txt"):
            continue
        reply = unwrap(_read(path))
        if not isinstance(reply, dict) or not isinstance(reply.get("activities"), list):
            raise BuildError(f"{path}: not a saved snaptrade_get_activities reply")
        if reply.get("account_id") in ids:
            found[ids[reply["account_id"]]] = reply["activities"]
    missing = [label for label in ids.values() if label not in found]
    if missing:
        raise BuildError(f"{folder}: no saved activities for {', '.join(missing)}")
    return {label: found[label] for label in ids.values()}


def read_positions(path, accounts):
    """Open positions with today's prices, from `positions.json`."""
    saved = _read(path)
    rows = saved.get("positions") if isinstance(saved, dict) else None
    if not isinstance(rows, list):
        raise BuildError(f"{path}: needs a positions list")
    return price_positions(rows, {a["label"] for a in accounts}, path)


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


def make_snapshot(activities, live, *, today, year):
    """The trades the page shows before its first refresh."""
    accounts = [
        build_trades(rows, label, today=today, year=year) for label, rows in activities.items()
    ]
    trades = [t for a in accounts for t in a["trades"]]
    trades.sort(key=lambda t: (t["exit_date"], t["entry_date"]))
    return {
        "trades": trades,
        "open_positions": [p for a in accounts for p in a["open_positions"]],
        "open_lots": [lot for a in accounts for lot in a["open_lots"]],
        "live": live,
        "snapshot_asof": today,
    }


def render(config, snapshot):
    """Fill the template. Every marker must be there once, or the page would ship broken."""
    page = (WEB / "template.html").read_text("utf-8")
    meta = {
        "name": "Options Trade Journal",
        "schemaVersion": 1,
        "description": "Options trades matched, grouped into spreads and journaled.",
        "mcpTools": [
            "mcp__snaptrade__snaptrade_get_activities",
            "mcp__snaptrade__snaptrade_get_option_positions",
        ],
        "mcpServerNames": ["snaptrade"],
    }
    parts = {
        "/*__META__*/": _embed(meta, indent=2),
        "/*__ENGINE__*/": (WEB / "engine.js").read_text("utf-8"),
        "/*__CONFIG__*/": _embed(config),
        "/*__SEED__*/": _embed(snapshot),
    }
    for marker in parts:
        if page.count(marker) != 1:
            raise BuildError(f"template.html: {marker} must appear exactly once")
    return re.sub("|".join(map(re.escape, parts)), lambda m: parts[m[0]], page)


def unwrap(reply):
    """A saved tool reply is the JSON itself, or `{"result": "<JSON text>"}` around it."""
    while isinstance(reply, dict) and isinstance(reply.get("result"), str):
        reply = json.loads(reply["result"])
    return reply


def _embed(value, indent=None):
    # A "</script>" inside a string would end the block it sits in.
    separators = None if indent else (",", ":")
    return json.dumps(value, indent=indent, separators=separators).replace("<", "\\u003c")


def _read(path):
    try:
        return json.loads(Path(path).read_text("utf-8"))
    except (OSError, ValueError) as error:
        raise BuildError(f"{path}: {error}") from error


def main(argv=None):
    parser = argparse.ArgumentParser(prog="options-journal", description=__doc__)
    parser.add_argument("--sample", action="store_true", help="use the made-up trades")
    parser.add_argument("--config", type=Path, default=CONFIG)
    parser.add_argument("--data", type=Path, default=DATA)
    parser.add_argument("--out", type=Path, help="default: DATA/build/journal.html")
    parser.add_argument("--today", type=date.fromisoformat, default=date.today())
    args = parser.parse_args(argv)
    try:
        if args.sample:
            from options_journal import sample

            config, activities, live = sample.CONFIG, sample.activities(), sample.live()
            today = sample.TODAY
            out = args.out or Path("build/sample.html")
        else:
            config = read_config(args.config)
            activities = read_activities(args.data / "activities", config["accounts"])
            live = read_positions(args.data / "positions.json", config["accounts"])
            today = args.today.isoformat()
            out = args.out or args.data / "build/journal.html"
        page = render(config, make_snapshot(activities, live, today=today, year=config["year"]))
    except BuildError as error:
        sys.exit(f"options-journal: {error}")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(page, "utf-8")
    print(out)


if __name__ == "__main__":
    main()
