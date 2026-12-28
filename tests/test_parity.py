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


CASES = {"sample": sample.activities()} | {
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
                    # Half a cent rounds differently in the two languages.
                    close = pytest.approx(other[field], abs=0.0101)
                    assert value == (close if isinstance(value, float) else other[field]), field


def test_the_tangled_cases_reach_every_kind_of_pairing():
    kinds = set()
    for name in CASES:
        for label, rows in CASES[name].items():
            for t in build_trades(rows, label, today=sample.TODAY, year="2026")["trades"]:
                kinds.add(t["spread_type"])
    assert kinds >= {"", "Calendar", "Diagonal", "Bull Put Spread", "Bear Call Spread"}
