"""Reading the saved replies, and refusing the ones a page cannot be built from."""

import json
import os
from datetime import date, datetime, timedelta

import pytest

from options_journal import build, sample

ACCOUNTS = sample.CONFIG["accounts"]
READABLE = sample.fill("2026-12-01", "DEMO 2027-01-15 P 200", sample.STO, -1, 300.0)
UNREADABLE = READABLE | {"units": "private"}
UNDATED = READABLE | {"option_symbol": READABLE["option_symbol"] | {"expiration_date": None}}
ENDLESS = READABLE | {"amount": float("inf")}
KINDLESS = READABLE | {"option_symbol": READABLE["option_symbol"] | {"option_type": "P"}}
NO_PRICE = ["Account A", sample.ticker("DEMO 2027-01-15 P 200"), 1, None, 1]


@pytest.fixture
def home(tmp_path):
    """A settings file and one saved reply of each kind, in an empty home."""
    accounts = [{"id": a["id"], "label": a["label"]} for a in ACCOUNTS]
    save(tmp_path / "config.json", {"year": 2026, "accounts": accounts})
    for name, account, rows in zip("ab", ACCOUNTS, sample.activities().values(), strict=True):
        reply(tmp_path / f"{name}.txt", account["id"], rows)
    save(tmp_path / "positions.json", {"positions": sample.positions()})
    return tmp_path


FILES = ("a.txt", "b.txt", "positions.json")


def save(path, value):
    path.write_text(json.dumps(value), "utf-8")


def reply(path, account_id, rows, **more):
    save(path, {"result": json.dumps({"account_id": account_id, "activities": rows, **more})})


def run(home, *files, data="data"):
    paths = ["--config", str(home / "config.json"), "--data", str(home / data)]
    build.main([*(str(home / f) for f in files), *paths])
    return (home / data / "build" / "journal.html").read_text("utf-8")


def block(page, name):
    return json.loads(page.split(f'id="{name}">')[1].split("</script>")[0])


def test_saved_replies_build_the_same_page_as_the_sample(home, tmp_path):
    build.main(["--sample", "--out", str(tmp_path / "sample.html")])
    expected = (tmp_path / "sample.html").read_text("utf-8")
    ours, theirs = block(run(home, *FILES), "seed-data"), block(expected, "seed-data")
    assert ours | {"snapshot_asof": ""} == theirs | {"snapshot_asof": ""}


def test_a_later_build_needs_only_what_is_new(home, capsys):
    whole = run(home, *FILES)
    rows = [row for account in sample.activities().values() for row in account]
    rows = [row for row in rows if row.get("option_symbol")]
    said = f"{len(rows)} option entries, the latest from {max(r['trade_date'] for r in rows)[:10]}"
    assert said in capsys.readouterr().out
    assert run(home) == whole
    assert run(home, *FILES) == whole  # the same history again is not a second copy of it
    save(home / "positions.json", {"positions": sample.positions()[1:]})
    fewer = block(run(home, "positions.json"), "seed-data")
    assert len(fewer["live"]) == len(sample.positions()) - 1
    assert fewer["history"] == block(whole, "seed-data")["history"]


def test_the_page_is_dated_by_its_oldest_file(home):
    def saved(name, day):
        when = datetime.fromisoformat(f"{day}T12:00").timestamp()
        os.utime(home / name, (when, when))

    for name, day in zip(FILES, ("2026-12-10", "2026-12-12", "2026-12-11"), strict=True):
        saved(name, day)
    assert block(run(home, *FILES), "seed-data")["snapshot_asof"] == "2026-12-10"
    saved("positions.json", "2026-12-09")
    assert block(run(home, "positions.json"), "seed-data")["snapshot_asof"] == "2026-12-09"


def test_the_page_carries_the_history_a_refresh_adds_to(home):
    history = block(run(home, *FILES), "seed-data")["history"]
    for label, rows in sample.activities().items():
        newest = max(r["trade_date"][:10] for r in rows)
        assert date.fromisoformat(newest) - date.fromisoformat(history[label]["from"]) == timedelta(
            7
        )
        for kept, row in zip(history[label]["rows"], filter(build._used, rows), strict=True):
            assert kept == {k: row.get(k) for k in kept}


def test_the_page_keeps_the_gaps_and_repeats_its_list_is_built_from():
    rows = sample.left_out()
    kept = build.make_snapshot({"Account A": rows}, [], saved="x")["history"]["Account A"]["rows"]
    fields = ("id", "trade_date", "type", "option_type", "units", "amount", "price")
    assert [[r[k] for k in fields] for r in kept] == [[r[k] for k in fields] for r in rows]


def test_an_account_with_no_activity_yet_asks_for_everything(home):
    reply(home / "b.txt", ACCOUNTS[1]["id"], [])
    seed = block(run(home, *FILES), "seed-data")
    assert seed["history"]["Account B"] == {"from": None, "rows": []}


def test_a_position_is_priced_as_worked_by_hand():
    contract = sample.ticker("DEMO 2027-01-15 P 200")
    (row,) = build.price_positions([["Account A", contract, -2, 6.4, 280.0]], {"Account A"}, "x")
    assert row == {
        "account": "Account A",
        "ticker": contract,
        "underlying": "DEMO",
        "expiry": "2027-01-15",
        "kind": "PUT",
        "strike": 200,
        "units": -2,
        "price": 6.4,
        "avg": 280.0,
        "pl": -720.0,
    }


def test_a_short_gains_when_its_price_falls():
    contract = sample.ticker("DEMO 2027-01-15 P 200")
    rows = [["Account A", contract, units, 1.0, 150.0] for units in (2, -2)]
    priced = build.price_positions(rows, {"Account A"}, "rows")
    assert [p["pl"] for p in priced] == [-100.0, 100.0]


@pytest.mark.parametrize(
    ("spoil", "message"),
    [
        (lambda h: (h / "config.json").unlink(), "No such file"),
        (lambda h: save(h / "config.json", {"year": 2026}), "needs an accounts list"),
        (lambda h: save(h / "config.json", {"accounts": ACCOUNTS}), "four-digit year"),
        (
            lambda h: save(h / "config.json", {"year": 2026, "accounts": [ACCOUNTS[0]] * 2}),
            "two accounts share one id",
        ),
        (
            lambda h: save(h / "config.json", {**sample.CONFIG, "storage": {"bucket": "x"}}),
            "storage needs a bucket and a profile",
        ),
        (lambda h: (h / "b.txt").unlink(), "No such file"),
        (lambda h: save(h / "b.txt", {"result": "{"}), "b.txt: .* not JSON"),
        (lambda h: save(h / "b.txt", {"error": "denied"}), "b.txt: not a saved"),
        (lambda h: save(h / "b.txt", []), "b.txt: not a saved"),
        (lambda h: reply(h / "b.txt", "someone else", []), "its account is not in the settings"),
        (
            lambda h: reply(h / "b.txt", ACCOUNTS[0]["id"], sample.activities()["Account A"]),
            "no stored activities for account 2 in the settings",
        ),
        (
            lambda h: reply(h / "b.txt", ACCOUNTS[1]["id"], [], start_date="2026-12-01"),
            "only a whole history can be stored",
        ),
        (
            lambda h: reply(h / "a.txt", ACCOUNTS[0]["id"], [UNREADABLE]),
            "account 1 in the settings has an activity this cannot read$",
        ),
        (
            lambda h: reply(h / "a.txt", ACCOUNTS[0]["id"], [READABLE, UNDATED]),
            "account 1 in the settings has an activity this cannot read$",
        ),
        (
            lambda h: reply(h / "b.txt", ACCOUNTS[1]["id"], [KINDLESS]),
            "account 2 in the settings has an activity this cannot read$",
        ),
        (
            lambda h: reply(h / "b.txt", ACCOUNTS[1]["id"], [ENDLESS]),
            "account 2 in the settings has an activity this cannot read$",
        ),
        (
            lambda h: save(h / "positions.json", {"positions": [NO_PRICE]}),
            "position 1 needs numbers",
        ),
        (lambda h: save(h / "positions.json", {"positions": [["Account A"]]}), "position 1"),
        (
            lambda h: save(h / "positions.json", {"positions": [["Account A", "DEMO", 1, 1, 1]]}),
            "no option ticker",
        ),
    ],
)
def test_bad_input_stops_the_build_and_stores_nothing(home, spoil, message):
    spoil(home)
    with pytest.raises(SystemExit, match=message):
        run(home, *FILES)
    assert not list((home / "data").glob("**/*"))


def test_text_in_the_data_cannot_end_its_script_block():
    snapshot = {"live": [{"underlying": "</script><script>alert(1)"}]}
    page = build.render(sample.CONFIG, snapshot)
    assert block(page, "seed-data") == snapshot


def test_a_built_page_goes_outside_the_repository_by_default():
    assert ".local/share" in str(build.DATA)
