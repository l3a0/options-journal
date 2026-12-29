"""Made-up trades for the tests and the sample page.

Every symbol, price and account here is invented. `tests/test_no_private_data.py` allows
option contracts on these symbols only, so a real trade pasted into the repo in a common form
fails the suite.
"""

import random
from datetime import date, timedelta

from options_journal.build import price_positions

SYMBOLS = ("DEMO", "FAKE", "MOCK", "TEST")
TODAY = "2026-12-18"
CONFIG = {
    "year": "2026",
    "accounts": [
        {"id": "00000000-0000-0000-0000-000000000001", "label": "Account A", "color": "#2563eb"},
        {"id": "00000000-0000-0000-0000-000000000002", "label": "Account B", "color": "#7c3aed"},
    ],
}


def fill(day, contract, op, units, amount):
    """One fill or event shaped like SnapTrade's. `contract` is "DEMO 2026-07-17 C 220"."""
    symbol, expiry, kind, strike = contract.split()
    event = op.startswith("OPTION")
    return {
        "id": f"{day}/{contract}/{op}/{units}/{amount}",
        "trade_date": f"{day}T00:00:00Z",
        "type": op if event else op.split("_")[0],
        "option_type": "" if event else op,
        "units": units,
        "amount": amount,
        "price": 0 if event else round(abs(amount / units) / 100, 4),
        "fee": 0,
        "option_symbol": {
            "ticker": ticker(contract),
            "strike_price": float(strike),
            "expiration_date": expiry,
            "option_type": "CALL" if kind == "C" else "PUT",
            "underlying_symbol": {"symbol": symbol},
        },
    }


def ticker(contract):
    """The 21-character contract name brokers use."""
    symbol, expiry, kind, strike = contract.split()
    return f"{symbol:<6}{expiry[2:].replace('-', '')}{kind}{round(float(strike) * 1000):08d}"


BTO, STO, BTC, STC = "BUY_TO_OPEN", "SELL_TO_OPEN", "BUY_TO_CLOSE", "SELL_TO_CLOSE"

SCENARIOS = {
    "credit spread filled in two parts": [
        fill("2026-03-02", "DEMO 2026-04-17 C 220", STO, -2, 400.0),
        fill("2026-03-02", "DEMO 2026-04-17 C 220", STO, -1, 230.0),
        fill("2026-03-02", "DEMO 2026-04-17 C 230", BTO, 3, -300.0),
        fill("2026-03-12", "DEMO 2026-04-17 C 220", BTC, 3, -270.0),
        fill("2026-03-12", "DEMO 2026-04-17 C 230", STC, -3, 105.0),
    ],
    "two spreads opened together pair by nearest strike": [
        fill("2026-05-04", "MOCK 2026-05-15 P 100", BTO, 4, -200.0),
        fill("2026-05-04", "MOCK 2026-05-15 P 105", STO, -4, 420.0),
        fill("2026-05-04", "MOCK 2026-05-15 P 125", BTO, 2, -900.0),
        fill("2026-05-04", "MOCK 2026-05-15 P 130", STO, -2, 1300.0),
        fill("2026-05-08", "MOCK 2026-05-15 P 100", STC, -4, 80.0),
        fill("2026-05-08", "MOCK 2026-05-15 P 105", BTC, 4, -180.0),
        fill("2026-05-08", "MOCK 2026-05-15 P 125", STC, -2, 500.0),
        fill("2026-05-08", "MOCK 2026-05-15 P 130", BTC, 2, -760.0),
    ],
    "an older short closes before the spread's own short": [
        fill("2026-06-01", "TEST 2026-06-26 P 50", STO, -1, 150.0),
        fill("2026-06-03", "TEST 2026-06-26 P 45", BTO, 2, -110.0),
        fill("2026-06-03", "TEST 2026-06-26 P 50", STO, -2, 260.0),
        fill("2026-06-10", "TEST 2026-06-26 P 45", STC, -2, 60.0),
        fill("2026-06-10", "TEST 2026-06-26 P 50", BTC, 2, -140.0),
        fill("2026-06-11", "TEST 2026-06-26 P 50", BTC, 1, -75.0),
    ],
    "calendar": [
        fill("2026-07-01", "FAKE 2026-07-31 C 80", STO, -2, 320.0),
        fill("2026-07-01", "FAKE 2026-10-16 C 80", BTO, 2, -900.0),
        fill("2026-07-20", "FAKE 2026-07-31 C 80", BTC, 2, -110.0),
        fill("2026-07-20", "FAKE 2026-10-16 C 80", STC, -2, 860.0),
    ],
    "two calendars opened together pair by equal strike": [
        fill("2026-07-06", "MOCK 2026-10-16 C 85", BTO, 1, -500.0),
        fill("2026-07-06", "MOCK 2026-10-16 C 90", BTO, 1, -380.0),
        fill("2026-07-06", "MOCK 2026-07-31 C 90", STO, -1, 140.0),
        fill("2026-07-06", "MOCK 2026-07-31 C 85", STO, -1, 210.0),
        fill("2026-07-22", "MOCK 2026-10-16 C 85", STC, -1, 540.0),
        fill("2026-07-22", "MOCK 2026-10-16 C 90", STC, -1, 400.0),
        fill("2026-07-22", "MOCK 2026-07-31 C 90", BTC, 1, -60.0),
        fill("2026-07-22", "MOCK 2026-07-31 C 85", BTC, 1, -120.0),
    ],
    "a later-expiring short is not covered by an earlier long": [
        fill("2026-08-03", "TEST 2026-08-21 P 55", BTO, 1, -130.0),
        fill("2026-08-05", "TEST 2026-09-18 P 50", STO, -1, 170.0),
        fill("2026-08-12", "TEST 2026-08-21 P 55", STC, -1, 90.0),
        fill("2026-08-12", "TEST 2026-09-18 P 50", BTC, 1, -100.0),
    ],
    "a call sold against a long-dated call bought earlier": [
        fill("2026-02-02", "DEMO 2027-12-17 C 150", BTO, 1, -5200.0),
        fill("2026-08-03", "DEMO 2026-08-21 C 240", STO, -1, 210.0),
        fill("2026-08-14", "DEMO 2026-08-21 C 240", BTC, 1, -90.0),
        fill("2026-08-14", "DEMO 2027-12-17 C 150", STC, -1, 6100.0),
    ],
    "expired short keeps its premium": [
        fill("2026-01-20", "MOCK 2026-02-20 P 90", STO, -3, 270.0),
        fill("2026-02-20", "MOCK 2026-02-20 P 90", "OPTIONEXPIRATION", 3, 0),
    ],
    "assigned short keeps its premium": [
        fill("2026-04-06", "FAKE 2026-04-24 P 75", STO, -1, 135.0),
        fill("2026-04-24", "FAKE 2026-04-24 P 75", "OPTIONASSIGNMENT", 1, 0),
    ],
    "exercised long books its cost": [
        fill("2026-09-01", "TEST 2026-09-18 C 60", BTO, 1, -340.0),
        fill("2026-09-18", "TEST 2026-09-18 C 60", "OPTIONEXERCISE", -1, 0),
    ],
    "one lot closed on two days": [
        fill("2026-10-01", "DEMO 2026-11-20 P 200", STO, -4, 1000.0),
        fill("2026-10-08", "DEMO 2026-11-20 P 200", BTC, 1, -100.0),
        fill("2026-10-15", "DEMO 2026-11-20 P 200", BTC, 3, -1500.0),
    ],
    "closed the year before": [
        fill("2025-10-01", "MOCK 2025-11-21 C 110", BTO, 1, -300.0),
        fill("2025-10-09", "MOCK 2025-11-21 C 110", STC, -1, 450.0),
    ],
    "opened the year before": [
        fill("2025-12-15", "MOCK 2026-01-16 C 120", BTO, 2, -500.0),
        fill("2026-01-06", "MOCK 2026-01-16 C 120", STC, -2, 640.0),
    ],
    "a close whose opening fill is missing": [
        fill("2026-03-20", "TEST 2026-04-17 C 65", STC, -1, 80.0),
    ],
    "a second round trip marked as closing on both sides": [
        fill("2026-08-25", "MOCK 2026-09-18 C 100", BTO, 2, -400.0),
        fill("2026-08-25", "MOCK 2026-09-18 C 105", STO, -2, 200.0),
        fill("2026-08-25", "MOCK 2026-09-18 C 100", STC, -2, 450.0),
        fill("2026-08-25", "MOCK 2026-09-18 C 105", BTC, 2, -230.0),
        fill("2026-08-25", "MOCK 2026-09-18 C 100", BTC, 2, -420.0),
        fill("2026-08-25", "MOCK 2026-09-18 C 105", STC, -2, 210.0),
        fill("2026-08-25", "MOCK 2026-09-18 C 100", STC, -2, 440.0),
        fill("2026-08-25", "MOCK 2026-09-18 C 105", BTC, 2, -220.0),
    ],
    "an expiry the broker never reported": [
        fill("2026-06-15", "FAKE 2026-07-17 C 95", BTO, 1, -60.0),
    ],
    "open positions": [
        fill("2026-12-01", "DEMO 2027-01-15 P 190", BTO, 2, -260.0),
        fill("2026-12-01", "DEMO 2027-01-15 P 200", STO, -2, 560.0),
        fill("2026-12-03", "MOCK 2027-01-15 C 130", STO, -1, 180.0),
        fill("2026-12-03", "MOCK 2027-03-19 C 130", BTO, 1, -420.0),
        fill("2026-11-02", "TEST 2027-12-17 C 40", BTO, 1, -2100.0),
        fill("2026-12-07", "TEST 2027-01-15 C 70", STO, -1, 95.0),
        fill("2026-12-10", "FAKE 2027-02-19 P 70", STO, -1, 240.0),
    ],
}


def left_out():
    """A history with every kind of entry the journal leaves out or doubts, and one plain trade."""
    twice = fill("2026-05-06", "MOCK 2026-06-18 C 100", STO, -1, 120.0)
    no_amount = fill("2026-05-07", "MOCK 2026-06-18 C 105", BTO, 1, -80.0) | {"amount": None}
    no_price = fill("2026-05-08", "MOCK 2026-06-18 C 105", STC, -1, 95.0) | {"price": None}
    moved = fill("2026-05-08", "MOCK 2026-06-18 C 105", STC, -1, 0.0)
    return [
        fill("2026-05-01", "DEMO 2026-06-18 C 100", BTO, 1, -100.0),
        fill("2026-05-04", "DEMO 2026-06-18 C 100", STC, -3, 390.0),
        fill("2026-05-05", "FAKE 2026-06-18 P 90", "BUY", 2, -150.0) | {"option_type": ""},
        fill("2026-05-05", "TEST 2026-06-18 P 90", STO, -2, 210.0),
        twice,
        dict(twice),
        fill("2026-05-11", "MOCK 2026-06-18 C 100", BTC, 2, -90.0),
        no_amount,
        no_price,
        moved | {"type": "TRANSFER", "option_type": ""},
        moved | {"id": "adjusted", "type": "ADJUSTMENT", "option_type": "", "amount": -7.0},
        fill("2026-05-12", "MOCK 2026-06-18 C 110", STO, -1, 60.0) | {"units": None},
        fill("2026-05-13", "TEST 2026-06-18 C 95", STO, -1, 70.0),
        fill("2026-05-14", "TEST 2026-06-18 C 95", "OPTIONASSIGNMENT", 1, -40.0),
        fill("2026-06-18", "DEMO 2026-06-18 C 110", "OPTIONEXPIRATION", -1, 0),
    ]


PRICES = {
    "DEMO 2027-01-15 P 190": 3.1,
    "DEMO 2027-01-15 P 200": 6.4,
    "MOCK 2027-01-15 C 130": 1.2,
    "MOCK 2027-03-19 C 130": 3.9,
    "TEST 2027-12-17 C 40": 23.5,
    "TEST 2027-01-15 C 70": 0.4,
    "FAKE 2027-02-19 P 70": 2.2,
}


def activities():
    """Both accounts' histories: every scenario, plus a year of ordinary trades."""
    first = [row for rows in SCENARIOS.values() for row in rows]
    first.append({"id": "dividend", "trade_date": "2026-03-31T00:00:00Z", "type": "DIVIDEND"})
    return {
        "Account A": first + random_spreads(seed=1, count=40),
        "Account B": random_spreads(seed=2, count=30),
    }


def random_spreads(*, seed, count):
    """Verticals opened and closed on random days of 2026. The same seed gives the same trades."""
    rng = random.Random(seed)
    rows = []
    for _ in range(count):
        opened = date(2026, 1, 5) + timedelta(days=rng.randrange(300))
        closed = opened + timedelta(days=rng.randrange(25))
        expiry = opened + timedelta(days=30)
        symbol, kind = rng.choice(SYMBOLS), rng.choice("CP")
        short = rng.randrange(60, 240, 5)
        long = short + (5 if kind == "C" else -5)
        size = rng.randrange(1, 6)
        credit = round(size * rng.uniform(80, 220), 2)
        cost = round(credit * rng.uniform(0.1, 2.2), 2)
        sold, bought = (f"{symbol} {expiry} {kind} {k}" for k in (short, long))
        rows += [
            fill(str(opened), sold, STO, -size, round(credit * 1.5, 2)),
            fill(str(opened), bought, BTO, size, round(credit * -0.5, 2)),
            fill(str(closed), sold, BTC, size, round(cost * -1.5, 2)),
            fill(str(closed), bought, STC, -size, round(cost * 0.5, 2)),
        ]
    return rows


def positions():
    """The open scenario's legs at made-up prices, as `positions.json` stores them."""
    rows = []
    for row in SCENARIOS["open positions"]:
        contract = row["id"].split("/")[1]
        cost = abs(row["amount"] / row["units"])
        rows.append(["Account A", ticker(contract), row["units"], PRICES[contract], cost])
    return rows


def live():
    """The same positions with their unrealized profit, as the page wants them."""
    return price_positions(positions(), {"Account A"}, "sample")
