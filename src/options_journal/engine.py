"""Turn a broker's activity history into closed trades and open positions.

`web/engine.js` is a second implementation of the same rules, because the page rebuilds its
trades in the browser when it refreshes. `tests/test_parity.py` holds the two together, so a
change to how fills are matched or legs are paired goes into both files.

The rules:

1. Fills are matched per contract, oldest lot first. A trade's direction comes from the lot
   that opened it, and a close consumes only lots of its own side.
2. An expiration, assignment or exercise closes the lot at zero, so a short keeps its premium
   and a long books its cost.
3. A buy and a sell of one contract on one day, both marked as closing with nothing open for
   either, are one round trip. It counts only when the sizes are equal.
4. Legs are paired into spreads for display, which never changes the total. Verticals pair
   first, nearest strikes first. What is left pairs across expiries as a calendar (same
   strike) or a diagonal.

A fill's `amount` is already net of fees, so realized profit is the sum of signed amounts.

What these rules leave out of the trades, and any fill whose own numbers are in doubt, comes back
as `left_out`. Listing a fill never changes how it is matched.
"""

from collections import defaultdict
from datetime import date

EPS = 1e-9
OPEN_OPS = {"BUY_TO_OPEN", "SELL_TO_OPEN"}
CLOSE_SIDES = {"SELL_TO_CLOSE": "Long", "BUY_TO_CLOSE": "Short"}
EVENTS = {
    "OPTIONEXPIRATION": "Expired",
    "OPTIONASSIGNMENT": "Assigned",
    "OPTIONEXERCISE": "Exercised",
}


def normalize(activities):
    """The option fills and lifecycle events, oldest first, opens before closes on one day."""
    rows = []
    for a in activities:
        symbol = a.get("option_symbol")
        if not symbol or not a.get("trade_date"):
            continue
        op, event = a.get("option_type") or "", EVENTS.get(a.get("type") or "")
        row = {
            "date": a["trade_date"][:10],
            "ticker": symbol.get("ticker") or "",
            "underlying": (symbol.get("underlying_symbol") or {}).get("symbol") or "",
            "expiry": symbol.get("expiration_date"),
            "kind": symbol.get("option_type"),
            "strike": symbol.get("strike_price"),
            "units": float(a.get("units") or 0),
            "amount": float(a.get("amount") or 0),
            "price": float(a.get("price") or 0),
            "reason": None,
            "opens": op in OPEN_OPS,
            "side": CLOSE_SIDES.get(op),
        }
        if not row["opens"] and row["side"] is None:
            if event is None:
                continue
            row.update(amount=0.0, price=0.0, reason=event)
        if row["units"]:
            rows.append(row)
    rows.sort(key=lambda r: (r["date"], not r["opens"]))
    return rows


def match_fills(activities, account, *, today, year):
    """First in, first out, per contract. Returns closed legs, open lots, round trips, and what
    matched nothing.

    Every fill builds the lots, and only closes from `year` on are returned. A lot past its
    expiry with no event expired without the broker reporting it, so it is left out.
    """
    lots, legs, strays = defaultdict(list), [], []
    for r in normalize(activities):
        queue = lots[r["ticker"]]
        if r["opens"]:
            keep = ("underlying", "expiry", "kind", "strike", "date", "price")
            queue.append({k: r[k] for k in keep} | {"qty": r["units"], "cash": r["amount"]})
            continue
        side = r["side"]
        if side is None:  # an event does not say which side it closes, so take the net side
            net = sum(lot["qty"] for lot in queue)
            side = "Long" if net > 0 else "Short" if net < 0 else None
        remaining = abs(r["units"])
        closing = remaining or 1.0
        while remaining > EPS:
            lot = next((x for x in queue if side in (None, _side(x))), None)
            if lot is None:
                break
            size = min(remaining, abs(lot["qty"]))
            open_cash = lot["cash"] * (size / abs(lot["qty"]))
            close_cash = r["amount"] * (size / closing)
            if r["date"] >= year:
                legs.append(
                    {
                        "account": account,
                        "ticker": r["ticker"],
                        "underlying": lot["underlying"],
                        "expiry": lot["expiry"],
                        "kind": lot["kind"],
                        "strike": lot["strike"],
                        "side": _side(lot),
                        "size": size,
                        "entry_date": lot["date"],
                        "exit_date": r["date"],
                        "entry_price": lot["price"],
                        "exit_price": r["price"],
                        "open_cash": open_cash,
                        "close_cash": close_cash,
                        "pl": open_cash + close_cash,
                        "reason": r["reason"],
                    }
                )
            lot["qty"] -= size if lot["qty"] > 0 else -size
            lot["cash"] -= open_cash
            remaining -= size
            if abs(lot["qty"]) < EPS:
                queue.remove(lot)
        if remaining > EPS and r["date"] >= year:
            strays.append(r | {"size": remaining, "cash": r["amount"] * (remaining / closing)})
    open_lots, left_out = [], []
    for ticker, queue in lots.items():
        for lot in queue:
            if abs(lot["qty"]) <= EPS:
                continue
            if lot["expiry"] and lot["expiry"] < today:
                if lot["expiry"] >= year:
                    action = "Bought" if lot["qty"] > 0 else "Sold"
                    size, cash = abs(lot["qty"]), lot["cash"]
                    left_out.append(
                        _left_out(account, "expired", lot["expiry"], ticker, action, size, cash)
                    )
                continue
            keep = ("underlying", "expiry", "kind", "strike", "qty", "cash", "date")
            open_lots.append({"account": account, "ticker": ticker} | {k: lot[k] for k in keep})
    round_trips, unmatched = _round_trips(strays, legs, account)
    for r in unmatched:
        action = r["reason"] or ("Bought" if r["side"] == "Short" else "Sold")
        left_out.append(
            _left_out(account, "unmatched", r["date"], r["ticker"], action, r["size"], r["cash"])
        )
    return legs, open_lots, round_trips, left_out


def doubtful_fills(activities, account, *, year):
    """Entries the broker sent with a part missing, or more than once.

    They are read by day, so a build and a refresh name the same copy of a repeat.
    """
    out, seen = [], set()
    for a in sorted(activities, key=lambda a: (a.get("trade_date") or "")[:10]):
        symbol = a.get("option_symbol")
        if not symbol or not a.get("trade_date"):
            continue
        op, kind = a.get("option_type") or "", a.get("type") or ""
        marked = op in OPEN_OPS or op in CLOSE_SIDES
        event = None if marked else EVENTS.get(kind)
        size, cash = abs(float(a.get("units") or 0)), float(a.get("amount") or 0)
        if not (marked or event or cash or kind in {"BUY", "SELL"}):
            continue  # such as a move between two account types
        why = []
        repeated = a.get("id") and a["id"] in seen
        if not marked and not event:
            why.append("unmarked")
            repeated = False  # neither copy is in a trade
        elif not size:
            why.append("no size")
            repeated = False
        elif event:
            why += ["event cash"] if cash else []
        elif a.get("amount") in (None, "") or (
            not cash and (a.get("price") in (None, "") or float(a["price"]))
        ):
            why.append("no amount")
        elif a.get("price") in (None, ""):
            why.append("no price")
        if repeated:
            why.append("repeated")
        seen.add(a.get("id"))
        side = op if marked else kind
        action = event or (
            "Bought" if side.startswith("BUY") else "Sold" if side.startswith("SELL") else kind
        )
        day = a["trade_date"][:10]
        if day >= year:
            ticker = symbol.get("ticker")
            out += [_left_out(account, w, day, ticker, action, size, cash) for w in why]
    return out


def _left_out(account, why, day, ticker, action, size, cash):
    return {
        "account": account,
        "why": why,
        "date": day,
        "ticker": ticker or "",
        "action": action,
        "size": size,
        "cash": cash,
    }


def _round_trips(strays, legs, account):
    """The day trades a broker marked as closing on both sides, one leg per contract and day.
    Returns them and the fills that belong to none.

    The broker does not say which side came first, so the leg takes the side of the contract's
    other trade that day, or else long. A wrong guess never changes the profit, but two legs of
    one spread that both read as long stay two trades.
    """
    out, unmatched = [], []
    for (ticker, day), fills in _grouped(strays, "ticker date").items():
        bought, sold = ([f for f in fills if f["side"] == s] for s in ("Short", "Long"))
        size = _add(f["size"] for f in bought)
        if not bought or abs(size - _add(f["size"] for f in sold)) > EPS:
            unmatched += fills
            continue
        unmatched += [f for f in fills if f["side"] is None]
        others = (x["side"] for x in legs if x["ticker"] == ticker and x["exit_date"] == day)
        side = next(others, "Long")
        first, last = (bought, sold) if side == "Long" else (sold, bought)
        open_cash, close_cash = (_add(f["cash"] for f in part) for part in (first, last))
        entry, exit_ = (_add(f["price"] * f["size"] for f in p) / size for p in (first, last))
        out.append(
            {
                "account": account,
                "ticker": ticker,
                **{k: fills[0][k] for k in ("underlying", "expiry", "kind", "strike")},
                "side": side,
                "size": size,
                "entry_date": day,
                "exit_date": day,
                "entry_price": entry,
                "exit_price": exit_,
                "open_cash": open_cash,
                "close_cash": close_cash,
                "pl": open_cash + close_cash,
                "reason": None,
            }
        )
    return out, unmatched


def combine_closed(legs):
    """Pair closed legs into spreads. A leg nothing pairs with stays a single-leg trade."""
    trades = []
    same_day, same_exit = defaultdict(list), defaultdict(list)
    for group in _grouped(legs, "account underlying expiry kind entry_date exit_date").values():
        longs, shorts = _split_sides(_merge_fills(group))
        for lg, sh in _nearest_strikes(longs, shorts):
            trades.append(_vertical(lg, sh))
        for leg in _left(longs + shorts):
            same_day[_key(leg, "account underlying kind entry_date exit_date")].append(leg)
    for pool in same_day.values():
        longs, shorts = _split_sides(pool)
        for lg, sh in _across_expiries(longs, shorts):
            trades.append(_cross_expiry(lg, sh))
        for leg in _left(longs + shorts):
            same_exit[_key(leg, "account underlying kind exit_date")].append(leg)
    for pool in same_exit.values():  # opened on different days, such as a call sold on a LEAPS
        longs, shorts = (sorted(s, key=lambda x: x["entry_date"]) for s in _split_sides(pool))
        for lg, sh in _across_expiries(longs, shorts, short_expires_first=True):
            trades.append(_cross_expiry(lg, sh))
        trades += [_single(leg) for leg in _left(longs + shorts)]
    return trades


def combine_open(open_lots):
    """The same pairing for lots still open, grouped by the day they were opened."""
    lots = [
        {**lot, "side": _side(lot), "size": abs(lot["qty"]), "open_cash": lot["cash"]}
        for lot in open_lots
    ]
    out = []
    same_day, rest = defaultdict(list), defaultdict(list)
    for group in _grouped(lots, "account underlying expiry kind date").values():
        longs, shorts = _split_sides(group)
        for lg, sh in _nearest_strikes(longs, shorts):
            low, high = sorted((lg["strike"], sh["strike"]))
            text = (
                f"{lg['underlying']} {_strike(low)}/{_strike(high)}{lg['kind'][0]} {lg['expiry']}"
            )
            out.append(_open_spread(lg, sh, _vertical_name(lg, sh), text))
        for lot in _left(longs + shorts):
            same_day[_key(lot, "account underlying kind date")].append(lot)
    for pool in same_day.values():
        longs, shorts = _split_sides(pool)
        for lg, sh in _across_expiries(longs, shorts):
            out.append(_open_spread(lg, sh, _cross_name(lg, sh), _cross_text(lg, sh, year=True)))
        for lot in _left(longs + shorts):
            rest[_key(lot, "account underlying kind")].append(lot)
    for pool in rest.values():
        longs, shorts = (sorted(s, key=lambda x: x["date"]) for s in _split_sides(pool))
        for lg, sh in _across_expiries(longs, shorts, short_expires_first=True):
            out.append(_open_spread(lg, sh, _cross_name(lg, sh), _cross_text(lg, sh, year=True)))
        for lot in _left(longs + shorts):
            out.append(
                {
                    "account": lot["account"],
                    "is_spread": False,
                    "spread_type": "",
                    "description": lot["ticker"],
                    "underlying": lot["underlying"],
                    "contracts": lot["size"],
                    "opened": lot["date"],
                    "cash_basis": round(lot["open_cash"], 2),
                }
            )
    return out


def build_trades(activities, account, *, today, year):
    """One account's closed trades, open positions, raw open lots, and what to doubt."""
    legs, open_lots, round_trips, left_out = match_fills(
        activities, account, today=today, year=year
    )
    left_out += doubtful_fills(activities, account, year=year)
    return {
        # Round trips pair among themselves and come last, so no other trade's note key changes.
        "trades": combine_closed(legs) + combine_closed(round_trips),
        "open_positions": combine_open(open_lots),
        "open_lots": open_lots,
        "left_out": sorted(left_out, key=lambda x: (x["date"], x["ticker"], x["why"])),
    }


def _add(values):
    """Add as JavaScript does. Python's sum() corrects rounding, and a spread opened at even
    money could then get another side, and so another note key, than the page gives it."""
    total = 0.0
    for value in values:
        total += value
    return total


def _side(lot):
    return "Long" if lot["qty"] > 0 else "Short"


def _key(leg, names):
    return tuple(leg[n] for n in names.split())


def _grouped(legs, names):
    groups = defaultdict(list)
    for leg in legs:
        groups[_key(leg, names)].append(leg)
    return groups


def _split_sides(legs):
    return tuple([x for x in legs if x["side"] == s and x["size"] > EPS] for s in ("Long", "Short"))


def _left(legs):
    return [x for x in legs if x["size"] > EPS]


def _merge_fills(group):
    """Fills of one side and strike become one leg, priced at their size-weighted average."""
    merged = {}
    for leg in group:
        m = merged.get((leg["side"], leg["strike"]))
        if m is None:
            zero = dict.fromkeys(("size", "open_cash", "close_cash", "pl", "paid", "got"), 0.0)
            m = merged[leg["side"], leg["strike"]] = leg | zero | {"reason": None}
        for k in ("size", "open_cash", "close_cash", "pl"):
            m[k] += leg[k]
        m["reason"] = m["reason"] or leg["reason"]
        m["paid"] += (leg["entry_price"] or 0) * leg["size"]
        m["got"] += (leg["exit_price"] or 0) * leg["size"]
    for m in merged.values():
        m["entry_price"] = m["paid"] / m["size"] if m["size"] else 0
        m["exit_price"] = m["got"] / m["size"] if m["size"] else 0
    return list(merged.values())


def _nearest_strikes(longs, shorts):
    """Pairs in order of strike distance. The caller shrinks both legs before asking again."""
    pairs = sorted(
        (abs(lg["strike"] - sh["strike"]), i, j)
        for i, lg in enumerate(longs)
        for j, sh in enumerate(shorts)
    )
    for _, i, j in pairs:
        if longs[i]["size"] > EPS and shorts[j]["size"] > EPS:
            yield longs[i], shorts[j]


def _across_expiries(longs, shorts, *, short_expires_first=False):
    """Pairs of different expiries, equal strikes before any strike."""
    for equal_strikes in (True, False):
        for lg in longs:
            for sh in shorts:
                if lg["size"] <= EPS:
                    break
                if sh["size"] <= EPS or sh["expiry"] == lg["expiry"]:
                    continue
                if short_expires_first and sh["expiry"] > lg["expiry"]:
                    continue
                if equal_strikes and sh["strike"] != lg["strike"]:
                    continue
                yield lg, sh


def _take(lg, sh, names):
    """Move the size both legs share out of them. Returns that size and its summed cash."""
    n = min(lg["size"], sh["size"])
    part_long, part_short = n / lg["size"], n / sh["size"]
    sums = [lg[k] * part_long + sh[k] * part_short for k in names]
    for leg, part in ((lg, part_long), (sh, part_short)):
        for k in names:
            leg[k] *= 1 - part
        leg["size"] -= n
    return n, sums


def _vertical_name(lg, sh):
    if lg["kind"] == "CALL":
        return "Bull Call Spread" if lg["strike"] < sh["strike"] else "Bear Call Spread"
    return "Bear Put Spread" if lg["strike"] > sh["strike"] else "Bull Put Spread"


def _cross_name(lg, sh):
    return "Calendar" if lg["strike"] == sh["strike"] else "Diagonal"


def _cross_text(lg, sh, *, year):
    near, far = (e if year else e[5:] for e in sorted((lg["expiry"], sh["expiry"])))
    head = f"{lg['underlying']} {_strike(lg['strike'])}"
    if lg["strike"] == sh["strike"]:
        return f"{head}{lg['kind'][0]} {near}/{far} CAL"
    return f"{head}/{_strike(sh['strike'])}{lg['kind'][0]} {near}/{far} DIAG"


def _vertical(lg, sh):
    low, high = sorted((lg["strike"], sh["strike"]))
    name = _vertical_name(lg, sh)
    market = f"{lg['underlying']} {_strike(low)}/{_strike(high)}{lg['kind'][0]} {lg['expiry'][5:]}"
    return _closed_spread(lg, sh, name, "Close Spread", market, lg["expiry"], abs(high - low))


def _cross_expiry(lg, sh):
    name = _cross_name(lg, sh)
    near, far = sorted((lg["expiry"], sh["expiry"]))
    market = _cross_text(lg, sh, year=False)
    return _closed_spread(lg, sh, name, f"Close {name}", market, near, 0) | {"far_expiry": far}


def _closed_spread(lg, sh, name, exit_name, market, expiry, width):
    n, (open_cash, close_cash, pl) = _take(lg, sh, ("open_cash", "close_cash", "pl"))
    entry = min(lg["entry_date"], sh["entry_date"])
    reason = lg["reason"] or sh["reason"]
    side = "Long" if open_cash < 0 else "Short"
    return {
        "account": lg["account"],
        "side": side,
        "is_spread": True,
        "spread_type": name,
        "buy_sell": "BUY" if side == "Long" else "SELL",
        "entry_name": name,
        "exit_name": reason or exit_name,
        "exit_reason": reason,
        "market": market,
        "underlying": lg["underlying"],
        "option_kind": lg["kind"],
        "entry_date": entry,
        "exit_date": lg["exit_date"],
        "entry_price": open_cash / n,
        "exit_price": close_cash / n,
        "size": n,
        "trade_pl": round(pl, 2),
        "bars_held": _days(entry, lg["exit_date"]),
        "expiry": expiry,
        "low_strike": min(lg["strike"], sh["strike"]),
        "high_strike": max(lg["strike"], sh["strike"]),
        "long_strike": lg["strike"],
        "short_strike": sh["strike"],
        "width": width,
        "strike": None,
        "entry_cash": round(open_cash, 2),
    }


def _single(leg):
    kind = "Call" if leg["kind"] == "CALL" else "Put"
    return {
        "account": leg["account"],
        "side": leg["side"],
        "is_spread": False,
        "spread_type": "",
        "buy_sell": "BUY" if leg["side"] == "Long" else "SELL",
        "entry_name": f"{leg['side']} {kind}",
        "exit_name": leg["reason"] or f"Close {leg['side']} {kind}",
        "exit_reason": leg["reason"],
        "market": leg["ticker"],
        "underlying": leg["underlying"],
        "option_kind": leg["kind"],
        "entry_date": leg["entry_date"],
        "exit_date": leg["exit_date"],
        "entry_price": leg["entry_price"],
        "exit_price": leg["exit_price"],
        "size": leg["size"],
        "trade_pl": round(leg["pl"], 2),
        "bars_held": _days(leg["entry_date"], leg["exit_date"]),
        "expiry": leg["expiry"],
        "strike": leg["strike"],
        "low_strike": None,
        "high_strike": None,
        "long_strike": None,
        "short_strike": None,
        "width": 0,
        "entry_cash": round(leg["open_cash"], 2),
    }


def _open_spread(lg, sh, name, text):
    n, (cash,) = _take(lg, sh, ("open_cash",))
    return {
        "account": lg["account"],
        "is_spread": True,
        "spread_type": name,
        "description": text,
        "underlying": lg["underlying"],
        "contracts": n,
        "opened": min(lg["date"], sh["date"]),
        "cash_basis": round(cash, 2),
    }


def _strike(value):
    """The shortest exact text, as JavaScript writes it, because it is part of a note's key."""
    return str(int(value)) if value == int(value) else repr(float(value))


def _days(start, end):
    return (date.fromisoformat(end) - date.fromisoformat(start)).days
