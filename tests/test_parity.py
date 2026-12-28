"""The page's JavaScript engine and engine.py must build the same trades, field for field."""

import json
import subprocess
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


def odd():
    """What the sample leaves out: a strike with decimals, open legs, and an event with a fee."""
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
    ]


CASES = {"sample": sample.activities(), "odd": {"Account A": odd()}} | {
    f"tangled {seed}": {"Account A": tangled(seed)} for seed in range(12)
}


@pytest.mark.parametrize("name", CASES)
def test_both_engines_agree(name):
    activities = CASES[name]
    settings = {"today": sample.TODAY, "year": "2026"}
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


def test_a_strike_is_written_whole():
    built = build_trades(odd(), "Account A", today=sample.TODAY, year="2026")
    names = [t["market"] for t in built["trades"]]
    names += [p["description"] for p in built["open_positions"]]
    assert "DEMO 142.5/147.125C 06-18" in names
    assert "MOCK 1229.5/1234.375P 2027-01-15" in names
