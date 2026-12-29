"""The page's JavaScript engine and engine.py must build the same trades, field for field."""

import json
import subprocess
from collections import Counter
from pathlib import Path

import pytest

from options_journal import sample
from options_journal.engine import build_trades

RUNNER = Path(__file__).parent / "js" / "engine_run.js"


def tangled(seed):
    """Random spreads squeezed onto one symbol and few days, so fills collide and overlap."""
    rows = sample.random_spreads(seed=seed, count=60)
    for row in rows:
        day = 1 + int(row["trade_date"][8:10]) % 5
        contract = row["option_symbol"]
        strike = 100 + contract["strike_price"] % 20
        contract |= {
            "strike_price": strike,
            "expiration_date": contract["expiration_date"][:4] + "-12-18",
            "underlying_symbol": {"symbol": "DEMO"},
        }
        month = 6 if row["option_type"].endswith("OPEN") else 7
        row["trade_date"] = f"2026-{month:02d}-{day:02d}T00:00:00Z"
        if seed % 2:
            contract["expiration_date"] = f"2026-{9 + day % 3:02d}-18"
        kind = contract["option_type"][0]
        contract["ticker"] = sample.ticker(f"DEMO {contract['expiration_date']} {kind} {strike}")
    return rows


def even_money():
    """A day trade, then one marked as closes whose three uneven fills cost what the sale paid.

    Then a round trip whose contract was last traded on another day, from the other side.
    """
    long, short, day = "FAKE 2026-09-18 C 100", "FAKE 2026-09-18 C 105", "2026-08-25"
    return [
        sample.fill(day, long, sample.BTO, 3, -400.0),
        sample.fill(day, short, sample.STO, -3, 200.0),
        sample.fill(day, long, sample.STC, -3, 450.0),
        sample.fill(day, short, sample.BTC, 3, -230.0),
        *(sample.fill(day, long, sample.BTC, 1, -cost) for cost in (88.34, 311.35, 52.36)),
        sample.fill(day, short, sample.STC, -3, 452.05),
        sample.fill(day, long, sample.STC, -3, 700.0),
        sample.fill(day, short, sample.BTC, 3, -400.0),
        sample.fill("2026-08-10", "FAKE 2026-09-18 P 90", sample.STO, -1, 90.0),
        sample.fill("2026-08-11", "FAKE 2026-09-18 P 90", sample.BTC, 1, -50.0),
        sample.fill(day, "FAKE 2026-09-18 P 90", sample.BTC, 1, -100.0),
        sample.fill(day, "FAKE 2026-09-18 P 90", sample.STC, -1, 130.0),
    ]


def odd():
    """What the sample leaves out: strikes with decimals, an event with a fee or too many units."""
    fill, sto, bto = sample.fill, sample.STO, sample.BTO
    return [
        fill("2026-05-01", "DEMO 2026-06-18 C 142.5", sto, -2, 300.0),
        fill("2026-05-01", "DEMO 2026-06-18 C 147.125", bto, 2, -120.0),
        fill("2026-06-18", "DEMO 2026-06-18 C 142.5", "OPTIONASSIGNMENT", 2, -5.0),
        fill("2026-06-18", "DEMO 2026-06-18 C 147.125", "OPTIONEXERCISE", -2, -5.0),
        fill("2026-12-01", "MOCK 2027-01-15 P 1234.375", sto, -3, 610.0),
        fill("2026-12-01", "MOCK 2027-01-15 P 1229.5", bto, 2, -210.0),
        fill("2026-12-02", "TEST 2027-01-15 C 52.5", sto, -1, 90.0),
        fill("2026-12-02", "TEST 2027-02-19 C 52.5", bto, 1, -160.0),
        fill("2026-12-03", "TEST 2027-03-19 C 57.5", bto, 1, -75.0),
        fill("2026-09-01", "MOCK 2026-09-18 C 100", bto, 2, -200.0),
        fill("2026-09-18", "MOCK 2026-09-18 C 100", "OPTIONEXPIRATION", -3, 0),
        fill("2026-09-18", "MOCK 2026-09-18 C 100", sample.BTC, 1, -5.0),
        fill("2026-09-01", "MOCK 2026-09-18 C 105", sto, -2, 200.0),
        fill("2026-09-18", "MOCK 2026-09-18 C 105", "OPTIONEXPIRATION", 3, 0),
        fill("2026-09-18", "MOCK 2026-09-18 C 105", sample.STC, -1, 5.0),
        *even_money(),
    ]


def left_out_last_year():
    """Entries on both sides of New Year, fills with no id, and an expiry beside a round trip."""
    contract, day = "MOCK 2026-08-25 C 100", "2026-08-25"
    rows = [
        sample.fill("2025-12-02", "DEMO 2025-12-19 C 100", sample.STO, -1, 80.0),
        sample.fill("2025-12-02", "DEMO 2026-01-16 C 105", sample.BTC, 1, -70.0),
        sample.fill("2025-12-02", "DEMO 2026-01-16 C 110", "SELL", -1, 60.0) | {"option_type": ""},
        sample.fill("2025-12-03", "DEMO 2026-01-16 C 115", sample.BTO, 1, -60.0),
        sample.fill(day, contract, sample.BTC, 2, -200.0),
        sample.fill(day, contract, sample.STC, -2, 260.0),
        sample.fill(day, contract, "OPTIONEXPIRATION", -1, 0),
    ]
    return [row | {"id": None} for row in rows]


def awkward():
    """Rows with a part missing, zeros the broker did send, and entries sent more than once."""
    fill, sto, btc = sample.fill, sample.STO, sample.BTC
    first = fill("2026-05-06", "MOCK 2026-06-18 C 100", sto, -1, 120.0)
    symbol = {k: v for k, v in first["option_symbol"].items() if k != "ticker"}
    nameless = first | {"option_symbol": symbol, "id": "x", "price": ""}
    expired = fill("2026-06-18", "DEMO 2026-06-18 C 100", "OPTIONEXPIRATION", -1, 0)
    unmarked = fill("2026-05-05", "FAKE 2026-06-18 P 90", "BUY", 2, -150.0) | {"option_type": ""}
    other = fill("2025-12-31", "MOCK 2026-06-18 C 105", sto, -1, 95.0)
    return [
        first | {"trade_date": "2026-05-07T00:00:00Z"},
        first,
        first | {"trade_date": "2026-05-08T00:00:00Z"},
        other,
        other | {"trade_date": "2026-01-02T00:00:00Z"},
        nameless,
        nameless | {"option_symbol": symbol | {"expiration_date": "2027-01-15"}, "id": "y"},
        fill("2026-05-06", "TEST 2027-01-15 C 100", sto, -1, 60.0) | {"units": 0},
        fill("2026-05-06", "TEST 2027-01-15 C 100", sto, -1, 60.0) | {"units": 0},
        fill("2026-05-07", "TEST 2027-01-15 C 100", sto, -1, 80.0),
        fill("2026-05-08", "TEST 2027-01-15 C 110", btc, 1, 0.0) | {"price": 0.5},
        fill("2026-05-08", "TEST 2027-01-15 C 100", btc, 1, 0.0) | {"price": 0},
        fill("2026-05-08", "TEST 2027-01-15 C 105", btc, 1, -5.0) | {"amount": ""},
        fill("2026-05-04", "DEMO 2026-06-18 C 100", sample.BTO, 2, -200.0),
        expired,
        expired,
        unmarked,
        unmarked,
        unmarked | {"id": None, "units": None, "amount": None},
        unmarked | {"id": "undated", "trade_date": None},
        unmarked | {"id": "s1", "type": "SELL", "amount": None, "price": None},
        expired | {"id": "e1", "units": None},
        expired | {"id": "e2", "amount": None, "price": None},
        {k: v for k, v in first.items() if k != "amount"} | {"id": "a1"},
        {k: v for k, v in first.items() if k != "price"} | {"id": "a2"},
        {k: v for k, v in first.items() if k not in {"amount", "price"}} | {"id": "a3"},
        first | {"id": "a4", "amount": "", "price": 0},
        first | {"id": "a5", "amount": 0, "price": None},
        {"id": "stock", "type": "BUY", "trade_date": "2026-05-05T00:00:00Z", "units": 10}
        | {"amount": -900.0, "price": 90.0, "option_type": None, "option_symbol": None},
    ]


def marked_as_closes(seed):
    """Day trades with every third one's opening fills marked as closing."""
    rows = sample.random_spreads(seed=seed, count=60)
    for i, row in enumerate(rows):
        row["trade_date"] = rows[i - i % 4]["trade_date"]
        if i // 4 % 3 == 0:
            row["option_type"] = row["option_type"].replace("OPEN", "CLOSE")
    contract = "MOCK 2025-11-21 C 110"
    return rows + [
        sample.fill("2025-10-09", contract, sample.BTC, 1, -300.0),
        sample.fill("2025-10-09", contract, sample.STC, -1, 450.0),
    ]


CASES = (
    {
        "sample": sample.activities(),
        "odd": {"Account A": odd()},
        "awkward": {"Account A": awkward()},
        "every year": {"Account A": awkward()},
        "left out": {"Account A": sample.left_out(), "Account B": left_out_last_year()},
    }
    | {f"tangled {seed}": {"Account A": tangled(seed)} for seed in range(12)}
    | {f"marked as closes {seed}": {"Account A": marked_as_closes(seed)} for seed in range(4)}
)


@pytest.mark.parametrize("name", CASES)
def test_both_engines_agree(name):
    activities = CASES[name]
    settings = {"today": sample.TODAY, "year": "" if name == "every year" else "2026"}
    ran = subprocess.run(
        ["node", str(RUNNER)],
        input=json.dumps({"activities": activities, **settings}),
        capture_output=True,
        text=True,
        check=True,
    )
    theirs = json.loads(ran.stdout)
    for label, rows in activities.items():
        ours = build_trades(rows, label, **settings)
        for part, items in ours.items():
            assert len(items) == len(theirs[label][part]), part
            for mine, other in zip(items, theirs[label][part], strict=True):
                assert mine.keys() == other.keys()
                for field, value in mine.items():
                    # The two languages round half a cent differently, in the fields kept to a cent.
                    room = 0.0101 if field in {"trade_pl", "entry_cash", "cash_basis"} else 1e-9
                    close = pytest.approx(other[field], abs=room)
                    assert value == (close if isinstance(value, float) else other[field]), field


def test_the_tangled_cases_reach_every_kind_of_pairing():
    kinds = set()
    for name in CASES:
        for label, rows in CASES[name].items():
            for t in build_trades(rows, label, today=sample.TODAY, year="2026")["trades"]:
                kinds.add(t["spread_type"])
    assert kinds >= {"", "Calendar", "Diagonal", "Bull Put Spread", "Bear Call Spread"}


def test_the_cases_reach_everything_that_can_be_left_out():
    found = set()
    for case in CASES.values():
        for label, rows in case.items():
            built = build_trades(rows, label, today=sample.TODAY, year="2026")
            found |= {(x["why"], x["action"]) for x in built["left_out"]}
    whys = {"unmatched", "unmarked", "expired", "repeated"}
    whys |= {"no amount", "no price", "no size", "event cash"}
    assert {why for why, _ in found} == whys
    for why in ("unmatched", "expired"):
        assert {(why, "Bought"), (why, "Sold")} <= found
    assert ("unmatched", "Expired") in found
    last_year = build_trades(left_out_last_year(), "A", today=sample.TODAY, year="2026")
    assert [(x["why"], x["action"]) for x in last_year["left_out"]] == [
        ("expired", "Bought"),
        ("unmatched", "Expired"),
    ]
    built = build_trades(awkward(), "A", today=sample.TODAY, year="2026")
    repeats = [(x["date"], x["action"]) for x in built["left_out"] if x["why"] == "repeated"]
    assert repeats == [
        ("2026-01-02", "Sold"),
        ("2026-05-07", "Sold"),
        ("2026-05-08", "Sold"),
        ("2026-06-18", "Expired"),
    ]
    assert [x["size"] for x in built["left_out"] if x["why"] == "unmarked"] == [2, 2, 0, 2]
    counts = Counter(x["why"] for x in built["left_out"])
    assert (counts["no size"], counts["no amount"], counts["no price"]) == (3, 6, 3)


def test_every_day_trade_marked_as_two_closes_is_counted():
    rows = marked_as_closes(0)
    built = build_trades(rows, "Account A", today=sample.TODAY, year="2026")
    total = sum(t["trade_pl"] for t in built["trades"])
    moved = sum(r["amount"] for r in rows if r["trade_date"] >= "2026")
    assert total == pytest.approx(moved, abs=0.05)


def test_a_strike_is_written_whole():
    built = build_trades(odd(), "Account A", today=sample.TODAY, year="2026")
    names = [t["market"] for t in built["trades"]]
    names += [p["description"] for p in built["open_positions"]]
    assert "DEMO 142.5/147.125C 06-18" in names
    assert "MOCK 1229.5/1234.375P 2027-01-15" in names
