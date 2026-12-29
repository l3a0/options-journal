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
        (
            "a second round trip marked as closing on both sides",
            [
                ("MOCK 100/105C 09-18", "Bull Call Spread", "Long", 2, -200.0, 20.0),
                ("MOCK 100/105C 09-18", "Bull Call Spread", "Long", 2, -210.0, 10.0),
            ],
        ),
        ("an expiry the broker never reported", []),
    ],
)
def test_a_scenario_closes_as_worked_by_hand(name, expected):
    assert closed(name) == expected


def strays(*sizes, days=("2026-08-25", "2026-08-25"), first=()):
    """One contract bought and then sold, both marked as closing."""
    contract, (bought, sold) = "MOCK 2026-09-18 C 100", sizes
    return [
        *(sample.fill(days[0], contract, *f) for f in first),
        sample.fill(days[0], contract, sample.BTC, bought, -100.0 * bought),
        sample.fill(days[1], contract, sample.STC, -sold, 130.0 * sold),
    ]


def test_a_round_trip_marked_as_two_closes_counts_only_when_it_is_whole():
    (trade,) = run(strays(2, 2))["trades"]
    assert (trade["side"], trade["entry_price"], trade["exit_price"]) == ("Long", 1.0, 1.3)
    assert (trade["size"], trade["entry_cash"], trade["trade_pl"]) == (2, -200.0, 60.0)
    assert run(strays(2, 3))["trades"] == []
    assert run(strays(2, 2, days=("2026-08-25", "2026-08-26")))["trades"] == []
    assert run(strays(2, 2), year="2027")["trades"] == []


def test_a_round_trip_takes_only_what_the_open_lots_left_and_their_side():
    """A sale of three, closed by a buy of five, leaves two bought against the two sold."""
    trades = run(strays(5, 2, first=[(sample.STO, -3, 360.0)]))["trades"]
    assert [(t["side"], t["size"], t["entry_cash"], t["trade_pl"]) for t in trades] == [
        ("Short", 3, 360.0, 60.0),
        ("Short", 2, 260.0, 60.0),
    ]


def test_an_expiration_is_never_half_of_a_round_trip():
    contract = "MOCK 2026-09-18 C 100"
    rows = [
        sample.fill("2026-09-01", contract, sample.BTO, 2, -200.0),
        sample.fill("2026-09-18", contract, "OPTIONEXPIRATION", -3, 0),
        sample.fill("2026-09-18", contract, sample.BTC, 1, -5.0),
    ]
    assert [(t["size"], t["trade_pl"]) for t in run(rows)["trades"]] == [(2, -200.0)]
    rows = [
        sample.fill("2026-09-01", contract, sample.STO, -2, 200.0),
        sample.fill("2026-09-18", contract, "OPTIONEXPIRATION", 3, 0),
        sample.fill("2026-09-18", contract, sample.STC, -1, 5.0),
    ]
    assert [(t["size"], t["trade_pl"]) for t in run(rows)["trades"]] == [(2, 200.0)]
    assert run([sample.fill("2026-09-18", contract, "OPTIONEXPIRATION", -1, 0)])["trades"] == []


def test_a_round_trip_adds_every_fill_and_ignores_a_trade_on_another_day():
    contract = "MOCK 2026-09-18 C 100"
    rows = [
        sample.fill("2026-08-20", contract, sample.STO, -1, 90.0),
        sample.fill("2026-08-21", contract, sample.BTC, 1, -50.0),
        *strays(1, 3),
        sample.fill("2026-08-26", contract, sample.BTC, 1, -100.0),
        sample.fill("2026-08-26", contract, sample.BTC, 1, -120.0),
        sample.fill("2026-08-26", contract, sample.STC, -2, 260.0),
    ]
    trades = run(rows)["trades"]
    assert [(t["side"], t["size"], t["entry_cash"], t["trade_pl"]) for t in trades] == [
        ("Short", 1, 90.0, 40.0),
        ("Long", 2, -220.0, 40.0),
    ]
    assert (trades[1]["entry_price"], trades[1]["exit_price"]) == pytest.approx((1.1, 1.3))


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


def left_out(rows, **settings):
    return [
        (x["why"], x["date"], x["action"], x["size"], x["ticker"], x["cash"])
        for x in run(rows, **settings)["left_out"]
    ]


def test_everything_left_out_or_in_doubt_is_listed():
    assert left_out(sample.left_out()) == [
        ("unmatched", "2026-05-04", "Sold", 2, "DEMO  260618C00100000", 260.0),
        ("unmarked", "2026-05-05", "Bought", 2, "FAKE  260618P00090000", -150.0),
        ("repeated", "2026-05-06", "Sold", 1, "MOCK  260618C00100000", 120.0),
        ("no amount", "2026-05-07", "Bought", 1, "MOCK  260618C00105000", 0.0),
        ("no price", "2026-05-08", "Sold", 1, "MOCK  260618C00105000", 95.0),
        ("unmarked", "2026-05-08", "ADJUSTMENT", 1, "MOCK  260618C00105000", -7.0),
        ("no size", "2026-05-12", "Sold", 0, "MOCK  260618C00110000", 60.0),
        ("event cash", "2026-05-14", "Assigned", 1, "TEST  260618C00095000", -40.0),
        ("unmatched", "2026-06-18", "Expired", 1, "DEMO  260618C00110000", 0.0),
        ("expired", "2026-06-18", "Sold", 2, "TEST  260618P00090000", 210.0),
    ]


def test_listing_a_fill_changes_no_total():
    """The repeat is counted both times and the fill with no amount as nothing, as before."""
    trades = run(sample.left_out())["trades"]
    assert sorted(t["trade_pl"] for t in trades) == [30.0, 70.0, 95.0, 150.0]


def test_a_repeat_is_named_by_its_day_and_a_real_price_of_zero_is_not_missing():
    first = sample.fill("2026-05-06", "MOCK 2026-06-18 C 100", sample.STO, -1, 120.0)
    second = first | {"trade_date": "2026-05-07T00:00:00Z"}
    for rows in ([first, second], [second, first]):
        assert [x[:2] for x in left_out(rows)][0] == ("repeated", "2026-05-07")
    worthless = sample.fill("2026-05-08", "MOCK 2026-06-18 C 100", sample.BTC, 1, -0.65)
    for amount in (-0.65, 0):
        assert left_out([first, worthless | {"price": 0, "amount": amount}]) == []
    for price in (0.5, None, ""):
        odd_zero = worthless | {"price": price, "amount": 0}
        assert [x[0] for x in left_out([first, odd_zero])] == ["no amount"]
    symbol = {k: v for k, v in first["option_symbol"].items() if k != "ticker"}
    nameless = first | {"option_symbol": symbol, "price": None}
    assert [x[4] for x in left_out([nameless], today="2026-05-07")] == [""]


def test_a_history_with_nothing_left_out_lists_nothing():
    whole = [
        "calendar",
        "expired short keeps its premium",
        "assigned short keeps its premium",
        "a second round trip marked as closing on both sides",
        "open positions",
    ]
    assert left_out([row for name in whole for row in sample.SCENARIOS[name]]) == []
    without_ids = [row | {"id": None} for row in sample.SCENARIOS["calendar"]]
    assert left_out(without_ids) == []


def test_only_the_years_asked_for_are_listed():
    rows = [
        sample.fill("2025-12-01", "DEMO 2026-01-16 C 100", sample.BTO, 1, -100.0),
        sample.fill("2025-12-02", "DEMO 2025-12-19 C 100", sample.STO, -1, 80.0),
        sample.fill("2025-12-02", "DEMO 2026-01-16 C 105", sample.BTC, 1, -70.0),
        sample.fill("2025-12-02", "DEMO 2026-01-16 C 110", "SELL", -1, 60.0) | {"option_type": ""},
    ]
    assert [x[:2] for x in left_out(rows)] == [("expired", "2026-01-16")]
    assert len(left_out(rows, year="")) == 4
    assert left_out(rows, today="2026-01-16") == []


def test_an_expiration_beside_a_whole_round_trip_is_still_listed():
    contract = "MOCK 2026-08-25 C 100"
    rows = [*strays(2, 2), sample.fill("2026-08-25", contract, "OPTIONEXPIRATION", -1, 0)]
    rows = [r | {"option_symbol": rows[-1]["option_symbol"]} for r in rows]
    assert [(x[0], x[2], x[3]) for x in left_out(rows)] == [("unmatched", "Expired", 1)]
    assert len(run(rows)["trades"]) == 1
