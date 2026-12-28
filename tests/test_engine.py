"""What each made-up scenario must come out as. The expected numbers are worked by hand."""

import pytest

from options_journal import sample
from options_journal.engine import build_trades


def run(rows, *, today=sample.TODAY, year="2026"):
    return build_trades(rows, "Account A", today=today, year=year)


def closed(name):
    trades = run(sample.SCENARIOS[name])["trades"]
    return [
        (t["market"], t["spread_type"], t["side"], t["size"], t["entry_cash"], t["trade_pl"])
        for t in trades
    ]


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        (
            "credit spread filled in two parts",
            [("DEMO 220/230C 04-17", "Bear Call Spread", "Short", 3, 330.0, 165.0)],
        ),
        (
            "two spreads opened together pair by nearest strike",
            [
                ("MOCK 100/105P 05-15", "Bull Put Spread", "Short", 4, 220.0, 120.0),
                ("MOCK 125/130P 05-15", "Bull Put Spread", "Short", 2, 400.0, 140.0),
            ],
        ),
        (
            "calendar",
            [("FAKE 80C 07-31/10-16 CAL", "Calendar", "Long", 2, -580.0, 170.0)],
        ),
        (
            "two calendars opened together pair by equal strike",
            [
                ("MOCK 85C 07-31/10-16 CAL", "Calendar", "Long", 1, -290.0, 130.0),
                ("MOCK 90C 07-31/10-16 CAL", "Calendar", "Long", 1, -240.0, 100.0),
            ],
        ),
        (
            "a later-expiring short is not covered by an earlier long",
            [
                ("TEST  260821P00055000", "", "Long", 1, -130.0, -40.0),
                ("TEST  260918P00050000", "", "Short", 1, 170.0, 70.0),
            ],
        ),
        (
            "a call sold against a long-dated call bought earlier",
            [("DEMO 150/240C 08-21/12-17 DIAG", "Diagonal", "Long", 1, -4990.0, 1020.0)],
        ),
        (
            "expired short keeps its premium",
            [("MOCK  260220P00090000", "", "Short", 3, 270.0, 270.0)],
        ),
        (
            "assigned short keeps its premium",
            [("FAKE  260424P00075000", "", "Short", 1, 135.0, 135.0)],
        ),
        (
            "exercised long books its cost",
            [("TEST  260918C00060000", "", "Long", 1, -340.0, -340.0)],
        ),
        (
            "one lot closed on two days",
            [
                ("DEMO  261120P00200000", "", "Short", 1, 250.0, 150.0),
                ("DEMO  261120P00200000", "", "Short", 3, 750.0, -750.0),
            ],
        ),
        ("closed the year before", []),
        (
            "opened the year before",
            [("MOCK  260116C00120000", "", "Long", 2, -500.0, 140.0)],
        ),
        ("a close whose opening fill is missing", []),
        ("an expiry the broker never reported", []),
    ],
)
def test_a_scenario_closes_as_worked_by_hand(name, expected):
    assert closed(name) == expected


def test_the_oldest_short_closes_first_and_total_profit_is_the_cash_that_moved():
    rows = sample.SCENARIOS["an older short closes before the spread's own short"]
    trades = run(rows)["trades"]
    # The first close of two takes the June 1 short and one of June 3's, so a single short
    # closes on each day and one long is left without a partner opened the same day.
    assert [(t["spread_type"], t["size"], t["trade_pl"]) for t in trades] == [
        ("Bull Put Spread", 1, 35.0),
        ("", 1, -25.0),
        ("", 1, 80.0),
        ("", 1, 55.0),
    ]
    assert sum(t["trade_pl"] for t in trades) == sum(r["amount"] for r in rows)


@pytest.mark.parametrize(
    ("event", "reason"),
    [
        ("expired short keeps its premium", "Expired"),
        ("assigned short keeps its premium", "Assigned"),
        ("exercised long books its cost", "Exercised"),
    ],
)
def test_an_event_names_why_the_trade_ended(event, reason):
    (trade,) = run(sample.SCENARIOS[event])["trades"]
    assert (trade["exit_reason"], trade["exit_name"]) == (reason, reason)


def test_open_legs_pair_the_same_way():
    out = run(sample.SCENARIOS["open positions"])
    assert [
        (p["description"], p["spread_type"], p["contracts"], p["opened"], p["cash_basis"])
        for p in out["open_positions"]
    ] == [
        ("DEMO 190/200P 2027-01-15", "Bull Put Spread", 2, "2026-12-01", 300.0),
        ("MOCK 130C 2027-01-15/2027-03-19 CAL", "Calendar", 1, "2026-12-03", -240.0),
        ("TEST 40/70C 2027-01-15/2027-12-17 DIAG", "Diagonal", 1, "2026-11-02", -2005.0),
        ("FAKE  270219P00070000", "", 1, "2026-12-10", 240.0),
    ]
    assert len(out["open_lots"]) == 7


def test_an_option_expiring_today_is_still_open():
    rows = sample.SCENARIOS["an expiry the broker never reported"]
    assert len(run(rows, today="2026-07-17")["open_positions"]) == 1
    assert run(rows, today="2026-07-18")["open_positions"] == []


def test_later_years_stay_in_view():
    rows = sample.SCENARIOS["closed the year before"] + sample.SCENARIOS["calendar"]
    assert len(run(rows, year="2025")["trades"]) == 2
    assert run(rows, year="2027")["trades"] == []


def test_pairing_never_changes_the_total():
    rows = sample.random_spreads(seed=3, count=80) + sample.SCENARIOS["one lot closed on two days"]
    out = run(rows)
    assert out["open_lots"] == []
    total = sum(t["trade_pl"] for t in out["trades"])
    assert total == pytest.approx(sum(r["amount"] for r in rows), abs=0.05)
