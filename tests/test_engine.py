"""What the page's engine must make of each made-up history. Expected numbers are worked by hand.

Node runs `web/engine.js`, the same file the page carries.
"""

import json
import subprocess
from datetime import date
from pathlib import Path

import pytest

from options_journal import sample

RUNNER = Path(__file__).parent / "js" / "engine_run.js"


def run(rows, *, today=sample.TODAY, year="2026"):
    asked = json.dumps({"activities": {"Account A": rows}, "today": today, "year": year})
    ran = subprocess.run(
        ["node", str(RUNNER)], input=asked, capture_output=True, text=True, check=True
    )
    return json.loads(ran.stdout)["Account A"]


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


@pytest.mark.parametrize("seed", range(12))
def test_however_legs_are_paired_every_dollar_and_contract_is_kept(seed):
    """Some seeds close a contract nothing opened, so their fills end in all three places."""
    rows = tangled(seed)
    out = run(rows)
    trades, lots, left = out["trades"], out["open_lots"], out["left_out"]
    assert bool(left) == bool(seed % 2)
    cash = [t["trade_pl"] for t in trades] + [x["cash"] for x in lots + left]
    assert sum(cash) == pytest.approx(sum(r["amount"] for r in rows), abs=0.01 * len(trades))
    # Each contract in a trade is one fill that began it and one that ended it.
    legs = sum(t["size"] * (2 if t["spread_type"] else 1) for t in trades)
    alone = sum(abs(x["qty"]) for x in lots) + sum(x["size"] for x in left)
    assert 2 * legs + alone == sum(abs(r["units"]) for r in rows)


def test_the_tangled_cases_reach_every_vertical_and_single_legs():
    kinds = {t["spread_type"] for seed in range(12) for t in run(tangled(seed))["trades"]}
    names = ("Bull Put", "Bear Put", "Bull Call", "Bear Call")
    assert kinds == {"", *(f"{name} Spread" for name in names)}


@pytest.mark.parametrize("seed", range(4))
def test_every_day_trade_marked_as_two_closes_is_counted(seed):
    rows = marked_as_closes(seed)
    total = sum(t["trade_pl"] for t in run(rows)["trades"])
    moved = sum(r["amount"] for r in rows if r["trade_date"] >= "2026")
    assert total == pytest.approx(moved, abs=0.05)


def test_strikes_are_written_whole_and_an_event_takes_only_what_is_open():
    out = run(odd())
    assert [
        (t["market"], t["side"], t["size"], t["entry_cash"], t["trade_pl"]) for t in out["trades"]
    ] == [
        ("DEMO 142.5/147.125C 06-18", "Short", 2, 180, 180),
        ("FAKE 100/105C 09-18", "Long", 3, -200, 20),
        ("MOCK 100/105C 09-18", "Short", 2, 0, 0),
        ("FAKE  260918P00090000", "Short", 1, 90, 40),
        ("FAKE 100/105C 09-18", "Long", 3, 0, 300),
        ("FAKE  260918P00090000", "Long", 1, -100, 30),
    ]
    assert [(p["description"], p["contracts"], p["cash_basis"]) for p in out["open_positions"]] == [
        ("MOCK 1229.5/1234.375P 2027-01-15", 2, 196.67),
        ("TEST 52.5C 2027-01-15/2027-02-19 CAL", 1, -70),
        ("MOCK  270115P01234375", 1, 203.33),
        ("TEST  270319C00057500", 1, -75),
    ]
    assert [(x["why"], x["date"], x["action"], x["size"], x["cash"]) for x in out["left_out"]] == [
        ("event cash", "2026-06-18", "Assigned", 2, -5),
        ("event cash", "2026-06-18", "Exercised", 2, -5),
        ("unmatched", "2026-09-18", "Expired", 1, 0),
        ("unmatched", "2026-09-18", "Bought", 1, -5),
        ("unmatched", "2026-09-18", "Expired", 1, 0),
        ("unmatched", "2026-09-18", "Sold", 1, 5),
    ]


def test_entries_on_both_sides_of_new_year():
    assert [(x[0], x[1], x[2]) for x in left_out(left_out_last_year())] == [
        ("expired", "2026-01-16", "Bought"),
        ("unmatched", "2026-08-25", "Expired"),
    ]


def test_rows_with_a_part_missing_and_entries_sent_more_than_once():
    out = run(awkward())
    assert [(t["market"], t["size"], t["trade_pl"]) for t in out["trades"]] == [
        ("TEST  270115C00100000", 1, 80),
        ("DEMO  260618C00100000", 2, -200),
    ]
    assert [(x["ticker"], x["qty"]) for x in out["open_lots"]] == [("", -1)]
    assert [(x["why"], x["date"], x["action"], x["size"], x["cash"]) for x in out["left_out"]] == [
        ("repeated", "2026-01-02", "Sold", 1, 95),
        ("unmarked", "2026-05-05", "Bought", 2, -150),
        ("unmarked", "2026-05-05", "Bought", 2, -150),
        ("unmarked", "2026-05-05", "Bought", 0, 0),
        ("unmarked", "2026-05-05", "Sold", 2, 0),
        ("no price", "2026-05-06", "Sold", 1, 120),
        ("no price", "2026-05-06", "Sold", 1, 120),
        *[("no amount", "2026-05-06", "Sold", 1, 0)] * 4,
        ("no price", "2026-05-06", "Sold", 1, 120),
        ("no size", "2026-05-06", "Sold", 0, 60),
        ("no size", "2026-05-06", "Sold", 0, 60),
        ("repeated", "2026-05-07", "Sold", 1, 120),
        ("repeated", "2026-05-08", "Sold", 1, 120),
        ("no amount", "2026-05-08", "Bought", 1, 0),
        ("unmatched", "2026-05-08", "Bought", 1, 0),
        ("no amount", "2026-05-08", "Bought", 1, 0),
        ("unmatched", "2026-05-08", "Bought", 1, 0),
        ("expired", "2026-06-18", "Sold", 1, 120),
        ("no size", "2026-06-18", "Expired", 0, 0),
        ("repeated", "2026-06-18", "Expired", 1, 0),
        ("unmatched", "2026-06-18", "Expired", 1, 0),
        *[("expired", "2026-06-18", "Sold", 1, cash) for cash in (120, 0, 120, 0, 0, 0, 120, 120)],
        *[("expired", "2026-06-18", "Sold", 1, 95)] * 2,
    ]
    assert len(run(awkward(), year="")["left_out"]) == len(out["left_out"])


def round_trip(opened, contract, size, each_in, closed, each_out):
    """A position opened and closed whole. Cash is per contract. `closed` may be an event."""
    day, how = closed if isinstance(closed, tuple) else (closed, None)
    ops = (sample.BTO, sample.STC) if each_in < 0 else (sample.STO, sample.BTC)
    sign = 1 if each_in < 0 else -1
    return [
        sample.fill(opened, contract, ops[0], sign * size, size * each_in),
        sample.fill(day, contract, how or ops[1], -sign * size, size * each_out),
    ]


# One side has more contracts than the other, so a leg is split and its cash with it.
# What is left of it pairs with the next strike, and the rest of it stands alone.
UNEQUAL = [
    (
        "verticals",
        [
            ("2026-03-02", "DEMO 2026-06-19 C 110", 1, -40, "2026-03-12", 10),
            ("2026-03-02", "DEMO 2026-06-19 C 100", 5, 200, "2026-03-12", -100),
            ("2026-03-02", "DEMO 2026-06-19 C 105", 3, -100, "2026-03-12", 30),
        ],
        [
            ("Bear Call Spread", 105, 100, "Short", 3, 300, 90),
            ("Bear Call Spread", 110, 100, "Short", 1, 160, 70),
            ("", None, None, "Short", 1, 200, 100),
        ],
    ),
    (
        "verticals with more bought than sold",
        [
            ("2026-03-02", "DEMO 2026-06-19 P 90", 1, 40, "2026-03-12", -10),
            ("2026-03-02", "DEMO 2026-06-19 P 100", 5, -200, "2026-03-12", 100),
            ("2026-03-02", "DEMO 2026-06-19 P 95", 3, 100, "2026-03-12", -30),
        ],
        [
            ("Bear Put Spread", 100, 95, "Long", 3, -300, -90),
            ("Bear Put Spread", 100, 90, "Long", 1, -160, -70),
            ("", None, None, "Long", 1, -200, -100),
        ],
    ),
    (
        "opened together, more of the near expiry",
        [
            ("2026-03-02", "FAKE 2026-07-17 C 80", 5, -100, "2026-03-12", 30),
            ("2026-03-02", "FAKE 2026-10-16 C 85", 1, 240, "2026-03-12", -200),
            ("2026-03-02", "FAKE 2026-10-16 C 80", 2, 300, "2026-03-12", -250),
        ],
        [
            ("Calendar", 80, 80, "Short", 2, 400, -40),
            ("Diagonal", 80, 85, "Short", 1, 140, -30),
            ("", None, None, "Long", 2, -200, -140),
        ],
    ),
    (
        "opened together, more of the far expiry",
        [
            ("2026-03-02", "MOCK 2026-07-17 P 95", 1, -150, "2026-03-12", 60),
            ("2026-03-02", "MOCK 2026-07-17 P 90", 2, -100, "2026-03-12", 30),
            ("2026-03-02", "MOCK 2026-10-16 P 90", 5, 300, "2026-03-12", -250),
        ],
        [
            ("Calendar", 90, 90, "Short", 2, 400, -40),
            ("Diagonal", 95, 90, "Short", 1, 150, -40),
            ("", None, None, "Short", 2, 600, 100),
        ],
    ),
    (
        "sold later against more bought earlier",
        [
            ("2026-02-02", "DEMO 2026-12-18 C 100", 5, -500, "2026-04-01", 600),
            ("2026-03-02", "DEMO 2026-06-19 C 110", 1, 100, "2026-04-01", -60),
            ("2026-03-02", "DEMO 2026-06-19 C 100", 2, 150, "2026-04-01", -120),
        ],
        [
            ("Calendar", 100, 100, "Long", 2, -700, 260),
            ("Diagonal", 100, 110, "Long", 1, -400, 140),
            ("", None, None, "Long", 2, -1000, 200),
        ],
    ),
    (
        "more sold later than was bought earlier",
        [
            ("2026-02-02", "TEST 2026-12-18 P 45", 1, -150, "2026-04-01", 170),
            ("2026-02-02", "TEST 2026-12-18 P 50", 2, -200, "2026-04-01", 260),
            ("2026-03-02", "TEST 2026-06-19 P 50", 5, 80, "2026-04-01", -30),
        ],
        [
            ("Calendar", 50, 50, "Long", 2, -240, 220),
            ("Diagonal", 45, 50, "Long", 1, -70, 70),
            ("", None, None, "Short", 2, 160, 100),
        ],
    ),
    (
        "the option bought first is covered first",
        [
            ("2026-02-03", "FAKE 2026-12-18 C 60", 1, -400, "2026-04-01", 410),
            ("2026-02-02", "FAKE 2026-12-18 C 65", 1, -300, "2026-04-01", 320),
            ("2026-03-02", "FAKE 2026-06-19 C 70", 1, 50, "2026-04-01", -20),
        ],
        [("Diagonal", 65, 70, "Long", 1, -250, 50), ("", None, None, "Long", 1, -400, 10)],
    ),
    (
        "the option sold first covers first",
        [
            ("2026-02-02", "MOCK 2026-12-18 P 42", 1, -400, "2026-04-01", 410),
            ("2026-03-03", "MOCK 2026-06-19 P 40", 1, 30, "2026-04-01", -10),
            ("2026-03-02", "MOCK 2026-06-19 P 45", 1, 50, "2026-04-01", -20),
        ],
        [("Diagonal", 42, 45, "Long", 1, -350, 40), ("", None, None, "Short", 1, 30, 20)],
    ),
]


@pytest.mark.parametrize(
    ("legs", "expected"), [c[1:] for c in UNEQUAL], ids=[c[0] for c in UNEQUAL]
)
def test_unequal_legs_split_their_cash_by_contract(legs, expected):
    rows = [row for leg in legs for row in round_trip(*leg)]
    trades = run(rows)["trades"]
    whole_order = sorted(
        (
            t["spread_type"],
            t["long_strike"],
            t["short_strike"],
            t["side"],
            t["size"],
            t["entry_cash"],
            t["trade_pl"],
        )
        for t in trades
    )
    assert whole_order == sorted(expected)
    for t in trades:
        assert t["buy_sell"] == {"Long": "BUY", "Short": "SELL"}[t["side"]]
        if t["spread_type"]:
            strikes = sorted([t["long_strike"], t["short_strike"]])
            assert [t["low_strike"], t["high_strike"]] == strikes
            vertical = t["spread_type"].endswith("Spread")
            assert t["width"] == (strikes[1] - strikes[0] if vertical else 0)
            assert t["entry_price"] * t["size"] == pytest.approx(t["entry_cash"])
            assert t["exit_price"] * t["size"] == pytest.approx(t["trade_pl"] - t["entry_cash"])
            assert (t["entry_name"], t["exit_reason"]) == (t["spread_type"], None)
            assert t["exit_name"] == f"Close {'Spread' if vertical else t['spread_type']}"
        else:
            kind = "Call" if " C " in legs[0][1] else "Put"
            assert (t["entry_name"], t["low_strike"]) == (f"{t['side']} {kind}", None)
        days = date.fromisoformat(t["exit_date"]) - date.fromisoformat(t["entry_date"])
        assert t["bars_held"] == days.days
    # The same legs still open pair the same way, for the same cash.
    still_open = run([r for r in rows if r["option_type"].endswith("OPEN")], today="2026-04-01")
    assert not still_open["trades"]
    assert sorted(
        (p["contracts"], p["cash_basis"]) for p in still_open["open_positions"]
    ) == sorted((size, cash) for *_, size, cash, _ in expected)


@pytest.mark.parametrize(
    ("sold_on", "far", "kind"),
    [
        ("2026-03-02", "2026-12-18", "Diagonal"),
        ("2026-04-02", "2026-12-18", "Diagonal"),
        ("2026-03-02", "2026-06-19", "Bull Call Spread"),
    ],
)
def test_a_pair_ends_by_the_event_that_ended_one_leg(sold_on, far, kind):
    expiry = ("2026-06-19", "OPTIONEXPIRATION")
    trades = run(
        round_trip("2026-03-02", f"DEMO {far} C 100", 1, -500, "2026-06-19", 450)
        + round_trip(sold_on, "DEMO 2026-06-19 C 110", 1, 90, expiry, 0)
    )["trades"]
    assert [
        (t["spread_type"], t["exit_name"], t["exit_reason"], t["entry_date"], t["trade_pl"])
        for t in trades
    ] == [(kind, "Expired", "Expired", "2026-03-02", 40)]


def still_open(legs):
    rows = [r for r in (row for leg in legs for row in round_trip(*leg)) if r["amount"]]
    opened = [r for r in rows if r["option_type"].endswith("OPEN")]
    return run(opened, today="2026-04-01")["open_positions"]


@pytest.mark.parametrize(
    ("bought", "sold", "paired"),
    [
        (100, (90, 105), "100/105"),
        (100, (120, 95), "95/100"),
        (100, (105, 95), "100/105"),  # equally near, so the first the broker listed
        (100, (95, 105), "95/100"),
    ],
)
def test_a_strike_pairs_with_the_nearest(bought, sold, paired):
    legs = [("2026-03-02", f"DEMO 2026-06-19 C {bought}", 1, -100, "2026-03-12", 50)]
    legs += [("2026-03-02", f"DEMO 2026-06-19 C {k}", 1, 90, "2026-03-12", -40) for k in sold]
    trades = run([row for leg in legs for row in round_trip(*leg)])["trades"]
    assert [t["market"] for t in trades if t["is_spread"]] == [f"DEMO {paired}C 06-19"]
    held = [p["description"] for p in still_open(legs) if p["is_spread"]]
    assert held == [f"DEMO {paired}C 2026-06-19"]


@pytest.mark.parametrize("sold_on", ["2026-03-02", "2026-03-03"])
def test_across_expiries_an_equal_strike_pairs_before_another(sold_on):
    legs = [
        ("2026-03-02", "MOCK 2026-12-18 P 80", 1, -500, "2026-03-12", 450),
        (sold_on, "MOCK 2026-06-19 P 85", 1, 90, "2026-03-12", -40),
        (sold_on, "MOCK 2026-06-19 P 80", 1, 70, "2026-03-12", -30),
    ]
    trades = run([row for leg in legs for row in round_trip(*leg)])["trades"]
    assert sorted((t["spread_type"], t["trade_pl"]) for t in trades) == [
        ("", 50),
        ("Calendar", -10),
    ]
    assert {(p["spread_type"], p["cash_basis"]) for p in still_open(legs) if p["is_spread"]} == {
        ("Calendar", -430)
    }


def test_an_event_closes_the_side_that_holds_more():
    contract = "FAKE 2026-06-19 C 100"
    out = run(
        [
            sample.fill("2026-03-02", contract, sample.BTO, 1, -50),
            sample.fill("2026-03-03", contract, sample.STO, -3, 180),
            sample.fill("2026-06-19", contract, "OPTIONASSIGNMENT", 2, 0),
        ],
        today="2026-06-19",
    )
    assert [(t["side"], t["size"], t["trade_pl"]) for t in out["trades"]] == [("Short", 2, 120)]
    assert [(x["qty"], x["cash"]) for x in out["open_lots"]] == [(1, -50), (-1, 60)]


def test_a_close_listed_before_the_opening_fill_of_its_day_still_finds_it():
    contract = "TEST 2026-06-19 P 50"
    out = run(
        [
            sample.fill("2026-03-02", contract, sample.STC, -2, 260),
            sample.fill("2026-03-02", contract, sample.BTO, 2, -200),
        ]
    )
    [trade] = out["trades"]
    assert (trade["entry_name"], trade["exit_name"]) == ("Long Put", "Close Long Put")
    assert (trade["trade_pl"], trade["bars_held"], out["left_out"]) == (60, 0, [])
