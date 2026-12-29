/* ============================================================================
   Trade engine. The page runs it on its stored history when it opens, and again
   on what a refresh adds. tests/test_engine.py runs it under Node.
   - per-contract FIFO realized P/L (oldest lot closed first);
     direction always from the OPEN lot (a close only consumes its matching side)
   - OPTIONEXPIRATION / OPTIONASSIGNMENT / OPTIONEXERCISE => close at $0 (premium retained)
   - a buy and a sell of one contract on one day, both marked as closing with nothing
     open for either, are one round trip when their sizes are equal
   - verticals combined for display; open positions past expiry are excluded as stale
   - what these rules leave out, and any fill whose own numbers are in doubt, is listed in
     leftOut, which never changes how a fill is matched
   `amount` is already net of fees.
   ============================================================================ */
(function (root) {
  var OPEN_OPS = { BUY_TO_OPEN: 1, SELL_TO_OPEN: 1 };
  var CLOSE_OPS = { BUY_TO_CLOSE: 1, SELL_TO_CLOSE: 1 };
  var EVENTS = { OPTIONEXPIRATION: 'Expired', OPTIONASSIGNMENT: 'Assigned', OPTIONEXERCISE: 'Exercised' };
  var EPS = 1e-9;

  function days(a, b) { return Math.round((new Date(b) - new Date(a)) / 86400000); }

  function normalize(activities) {
    var rows = [];
    for (var i = 0; i < activities.length; i++) {
      var a = activities[i], os = a.option_symbol;
      if (!os || !a.trade_date) continue;
      var op = a.option_type || '', typ = a.type || '';
      var rec = {
        date: a.trade_date.slice(0, 10), ticker: os.ticker || '',
        underlying: (os.underlying_symbol || {}).symbol || '',
        expiry: os.expiration_date, kind: os.option_type, strike: os.strike_price,
        units: +a.units || 0, amount: +a.amount || 0, price: +a.price || 0, reason: null
      };
      if (OPEN_OPS[op]) rec.act = 'open';
      else if (CLOSE_OPS[op]) { rec.act = 'close'; rec.closeSide = (op === 'BUY_TO_CLOSE') ? 'short' : 'long'; }
      else if (EVENTS[typ]) { rec.act = 'close'; rec.amount = 0; rec.price = 0; rec.reason = EVENTS[typ]; rec.closeSide = 'auto'; }
      else continue;
      if (rec.units) rows.push(rec);
    }
    rows.sort(function (x, y) {
      if (x.date !== y.date) return x.date < y.date ? -1 : 1;
      return (x.act === 'open' ? 0 : 1) - (y.act === 'open' ? 0 : 1);
    });
    return rows;
  }

  function realizedLegs(activities, account, today, year) {
    var lots = {}, legTrades = [], openLots = [], strays = [], leftOut = [];
    var rows = normalize(activities);
    for (var i = 0; i < rows.length; i++) {
      var r = rows[i], tk = r.ticker;
      if (r.act === 'open') {
        (lots[tk] = lots[tk] || []).push({
          qty: r.units, cash: r.amount, date: r.date, price: r.price,
          underlying: r.underlying, expiry: r.expiry, kind: r.kind, strike: r.strike
        });
        continue;
      }
      // a close consumes a lot of the MATCHING side: SELL_TO_CLOSE->long, BUY_TO_CLOSE->short.
      // lifecycle events (assign/exercise/expire) use the net side of whatever is open for that contract.
      var wantSign = r.closeSide === 'long' ? 1 : (r.closeSide === 'short' ? -1 : 0);
      if (wantSign === 0) { var net = 0, q0 = lots[tk] || []; for (var z = 0; z < q0.length; z++) net += q0[z].qty; wantSign = net > 0 ? 1 : (net < 0 ? -1 : 0); }
      var remaining = Math.abs(r.units), closeUnits = Math.abs(r.units) || 1;
      while (remaining > EPS && lots[tk] && lots[tk].length) {
        // FIFO: close the oldest matching-side lot first.
        var li = -1;
        for (var z2 = 0; z2 < lots[tk].length; z2++) { var qq = lots[tk][z2].qty; if (wantSign === 0 || (wantSign > 0 && qq > 0) || (wantSign < 0 && qq < 0)) { li = z2; break; } }
        if (li < 0) break; // no lot of the matching side remains
        var lot = lots[tk][li];
        var chunk = Math.min(remaining, Math.abs(lot.qty));
        var openAlloc = lot.cash * (chunk / Math.abs(lot.qty));
        var closeAlloc = r.amount * (chunk / closeUnits);
        var pl = openAlloc + closeAlloc;
        var side = lot.qty > 0 ? 'Long' : 'Short';
        if (r.date >= year) {
          legTrades.push({
            account: account, ticker: tk, underlying: lot.underlying, expiry: lot.expiry,
            kind: lot.kind, strike: lot.strike, side: side, size: chunk,
            entry_date: lot.date, exit_date: r.date, entry_price: lot.price, exit_price: r.price,
            open_cash: openAlloc, close_cash: closeAlloc, pl: pl, reason: r.reason
          });
        }
        lot.qty -= chunk * (lot.qty > 0 ? 1 : -1);
        lot.cash -= openAlloc;
        remaining -= chunk;
        if (Math.abs(lot.qty) < EPS) lots[tk].splice(li, 1);
      }
      if (remaining > EPS && r.date >= year)
        strays.push({ fill: r, size: remaining, cash: r.amount * (remaining / closeUnits) });
    }
    for (var t in lots) {
      for (var j = 0; j < lots[t].length; j++) {
        var L = lots[t][j];
        if (Math.abs(L.qty) > EPS) {
          if (L.expiry && L.expiry < today) { // expired, and the broker never reported it
            if (L.expiry >= year) leftOut.push(leftOutItem(account, 'expired', L.expiry, t, L.qty > 0 ? 'Bought' : 'Sold', Math.abs(L.qty), L.cash));
            continue;
          }
          openLots.push({ account: account, ticker: t, underlying: L.underlying, expiry: L.expiry,
            kind: L.kind, strike: L.strike, qty: L.qty, cash: L.cash, date: L.date });
        }
      }
    }
    var trips = roundTrips(strays, legTrades, account);
    trips.unmatched.forEach(function (s) {
      var f = s.fill;
      leftOut.push(leftOutItem(account, 'unmatched', f.date, f.ticker, f.reason || (f.closeSide === 'short' ? 'Bought' : 'Sold'), s.size, s.cash));
    });
    return { legTrades: legTrades, openLots: openLots, roundTrips: trips.legs, leftOut: leftOut };
  }

  function leftOutItem(account, why, date, ticker, action, size, cash) {
    return { account: account, why: why, date: date, ticker: ticker || '', action: action, size: size, cash: cash };
  }

  // Entries sent more than once, or with a part missing or at odds with the rest. Read by day, so a
  // build and a refresh name the same copy of a repeat.
  function doubtfulFills(activities, account, year) {
    var out = [], seen = new Set();
    var day = function (a) { return (a.trade_date || '').slice(0, 10); };
    activities.slice().sort(function (x, y) { return day(x) < day(y) ? -1 : (day(x) > day(y) ? 1 : 0); }).forEach(function (a) {
      var os = a.option_symbol, op = a.option_type || '', typ = a.type || '';
      if (!os || !a.trade_date) return;
      var marked = !!(OPEN_OPS[op] || CLOSE_OPS[op]), event = marked ? undefined : EVENTS[typ];
      var size = Math.abs(+a.units || 0), cash = +a.amount || 0;
      if (!marked && !event && !cash && typ !== 'BUY' && typ !== 'SELL') return; // such as a move between two account types
      var why = [], repeated = a.id && seen.has(a.id);
      if (!marked && !event) { why.push('unmarked'); repeated = false; } // neither copy is in a trade
      else if (!size) { why.push('no size'); repeated = false; }
      else if (event) { if (cash) why.push('event cash'); }
      else if (a.amount == null || a.amount === '' || (!cash && (a.price == null || a.price === '' || +a.price))) why.push('no amount');
      else if (a.price == null || a.price === '') why.push('no price');
      if (repeated) why.push('repeated');
      seen.add(a.id);
      var side = marked ? op : typ;
      var action = event || (side.indexOf('BUY') === 0 ? 'Bought' : (side.indexOf('SELL') === 0 ? 'Sold' : typ));
      if (day(a) >= year) why.forEach(function (w) { out.push(leftOutItem(account, w, day(a), os.ticker, action, size, cash)); });
    });
    return out;
  }

  // Day trades the broker marked as closing on both sides, one leg per contract and day. Which side
  // came first is unknown: take the side of the contract's other trade that day, or else long.
  // The fills that belong to none come back as unmatched.
  function roundTrips(strays, legs, account) {
    var groups = {}, out = [], unmatched = [];
    strays.forEach(function (s) { var k = s.fill.ticker + '|' + s.fill.date; (groups[k] = groups[k] || []).push(s); });
    var total = function (part, of) { return part.reduce(function (n, s) { return n + of(s); }, 0); };
    var sizeOf = function (s) { return s.size; }, cashOf = function (s) { return s.cash; };
    var paidOf = function (s) { return s.fill.price * s.size; };
    for (var k in groups) {
      var bought = groups[k].filter(function (s) { return s.fill.closeSide === 'short'; });
      var sold = groups[k].filter(function (s) { return s.fill.closeSide === 'long'; });
      var size = total(bought, sizeOf), f = groups[k][0].fill;
      if (!bought.length || Math.abs(size - total(sold, sizeOf)) > EPS) { unmatched = unmatched.concat(groups[k]); continue; }
      unmatched = unmatched.concat(groups[k].filter(function (s) { return s.fill.closeSide === 'auto'; }));
      var other = legs.find(function (x) { return x.ticker === f.ticker && x.exit_date === f.date; });
      var side = other ? other.side : 'Long';
      var first = side === 'Long' ? bought : sold, last = side === 'Long' ? sold : bought;
      var openCash = total(first, cashOf), closeCash = total(last, cashOf);
      out.push({
        account: account, ticker: f.ticker, underlying: f.underlying, expiry: f.expiry,
        kind: f.kind, strike: f.strike, side: side, size: size,
        entry_date: f.date, exit_date: f.date,
        entry_price: total(first, paidOf) / size, exit_price: total(last, paidOf) / size,
        open_cash: openCash, close_cash: closeCash, pl: openCash + closeCash, reason: null
      });
    }
    return { legs: out, unmatched: unmatched };
  }

  function spreadName(kind, longK, shortK) {
    if (kind === 'CALL') return longK < shortK ? 'Bull Call Spread' : 'Bear Call Spread';
    return longK > shortK ? 'Bear Put Spread' : 'Bull Put Spread';
  }
  function r2(n) { return Math.round(n * 100) / 100; }

  function singleTrade(L) {
    var kindName = L.kind === 'CALL' ? 'Call' : 'Put';
    return {
      account: L.account, side: L.side, is_spread: false, spread_type: '',
      buy_sell: L.side === 'Long' ? 'BUY' : 'SELL',
      entry_name: L.side + ' ' + kindName,
      exit_name: L.reason || ('Close ' + L.side + ' ' + kindName), exit_reason: L.reason,
      market: L.ticker, underlying: L.underlying, option_kind: L.kind,
      entry_date: L.entry_date, exit_date: L.exit_date,
      entry_price: L.entry_price, exit_price: L.exit_price,
      size: L.size, trade_pl: r2(L.pl), bars_held: days(L.entry_date, L.exit_date),
      expiry: L.expiry, strike: L.strike, low_strike: null, high_strike: null,
      long_strike: null, short_strike: null, width: 0, entry_cash: r2(L.open_cash)
    };
  }

  function combineSpreads(legs) {
    // group by structure only (NOT size) so split/asymmetric fills can still pair
    var groups = {}, calPool = {}, pool3 = {}, k, i;
    for (i = 0; i < legs.length; i++) {
      var L = legs[i];
      k = [L.account, L.underlying, L.expiry, L.kind, L.entry_date, L.exit_date].join('|');
      (groups[k] = groups[k] || []).push(L);
    }
    var trades = [];
    for (k in groups) {
      var g = groups[k];
      // aggregate legs sharing (side, strike) so multiple fills become one leg
      var aggMap = {};
      for (i = 0; i < g.length; i++) {
        var L2 = g[i], ak = L2.side + '|' + L2.strike, a = aggMap[ak];
        if (!a) a = aggMap[ak] = { account: L2.account, underlying: L2.underlying, expiry: L2.expiry, kind: L2.kind,
          entry_date: L2.entry_date, exit_date: L2.exit_date, side: L2.side, strike: L2.strike, ticker: L2.ticker,
          size: 0, open_cash: 0, close_cash: 0, pl: 0, reason: null, ep: 0, xp: 0 };
        a.size += L2.size; a.open_cash += L2.open_cash; a.close_cash += L2.close_cash; a.pl += L2.pl;
        a.reason = a.reason || L2.reason; a.ep += (L2.entry_price || 0) * L2.size; a.xp += (L2.exit_price || 0) * L2.size;
      }
      var aggs = Object.keys(aggMap).map(function (x) { var a = aggMap[x]; a.entry_price = a.size ? a.ep / a.size : 0; a.exit_price = a.size ? a.xp / a.size : 0; return a; });
      var longs = aggs.filter(function (x) { return x.side === 'Long' && x.size > EPS; });
      var shorts = aggs.filter(function (x) { return x.side === 'Short' && x.size > EPS; });
      // quantity-match longs vs shorts, nearest strikes first (so 100/105 and 125/130 pair, not 100/130)
      var cands = [];
      for (var ci = 0; ci < longs.length; ci++) for (var cj = 0; cj < shorts.length; cj++)
        cands.push([ci, cj, Math.abs(longs[ci].strike - shorts[cj].strike)]);
      cands.sort(function (x, y) { return x[2] - y[2] || x[0] - y[0] || x[1] - y[1]; });
      for (var cc = 0; cc < cands.length; cc++) {
        var lg = longs[cands[cc][0]], sh = shorts[cands[cc][1]];
        if (lg.size <= EPS || sh.size <= EPS) continue;
        var n = Math.min(lg.size, sh.size), fL = n / lg.size, fS = n / sh.size;
        var openCash = lg.open_cash * fL + sh.open_cash * fS;
        var closeCash = lg.close_cash * fL + sh.close_cash * fS;
        var pl = lg.pl * fL + sh.pl * fS;
        var low = Math.min(lg.strike, sh.strike), high = Math.max(lg.strike, sh.strike);
        var side = openCash < 0 ? 'Long' : 'Short';
        var reason = lg.reason || sh.reason, kind = lg.kind;
        trades.push({
          account: lg.account, side: side, is_spread: true,
          spread_type: spreadName(kind, lg.strike, sh.strike),
          buy_sell: side === 'Long' ? 'BUY' : 'SELL',
          entry_name: spreadName(kind, lg.strike, sh.strike),
          exit_name: reason || 'Close Spread', exit_reason: reason,
          market: lg.underlying + ' ' + fmtK(low) + '/' + fmtK(high) + kind[0] + ' ' + lg.expiry.slice(5),
          underlying: lg.underlying, option_kind: kind,
          entry_date: lg.entry_date, exit_date: lg.exit_date,
          entry_price: n ? openCash / n : 0, exit_price: n ? closeCash / n : 0,
          size: n, trade_pl: r2(pl), bars_held: days(lg.entry_date, lg.exit_date),
          expiry: lg.expiry, low_strike: low, high_strike: high,
          long_strike: lg.strike, short_strike: sh.strike, width: Math.abs(high - low),
          strike: null, entry_cash: r2(openCash)
        });
        lg.open_cash *= (1 - fL); lg.close_cash *= (1 - fL); lg.pl *= (1 - fL); lg.size -= n;
        sh.open_cash *= (1 - fS); sh.close_cash *= (1 - fS); sh.pl *= (1 - fS); sh.size -= n;
      }
      // leftovers go to a second stage that pairs across expiries (calendars/diagonals)
      var leftover = longs.concat(shorts);
      for (i = 0; i < leftover.length; i++) {
        if (leftover[i].size > EPS) {
          var ck = [leftover[i].account, leftover[i].underlying, leftover[i].kind, leftover[i].entry_date, leftover[i].exit_date].join('|');
          (calPool[ck] = calPool[ck] || []).push(leftover[i]);
        }
      }
    }
    // ---- stage 2: pair opposite-side leftovers with DIFFERENT expiries opened/closed together ----
    // same strike -> Calendar; different strike -> Diagonal. Runs only on what verticals didn't consume.
    for (k in calPool) {
      var pool = calPool[k];
      var pLongs = pool.filter(function (x) { return x.side === 'Long' && x.size > EPS; });
      var pShorts = pool.filter(function (x) { return x.side === 'Short' && x.size > EPS; });
      for (var pass = 0; pass < 2; pass++) {          // pass 0: same-strike (Calendar) first; pass 1: any strike (Diagonal)
        for (var a2 = 0; a2 < pLongs.length; a2++) {
          var lg2 = pLongs[a2];
          if (lg2.size <= EPS) continue;
          for (var b2 = 0; b2 < pShorts.length; b2++) {
            var sh2 = pShorts[b2];
            if (sh2.size <= EPS || sh2.expiry === lg2.expiry) continue;
            if (pass === 0 && sh2.strike !== lg2.strike) continue;
            var n2 = Math.min(lg2.size, sh2.size), fL2 = n2 / lg2.size, fS2 = n2 / sh2.size;
            var oc = lg2.open_cash * fL2 + sh2.open_cash * fS2;
            var cc = lg2.close_cash * fL2 + sh2.close_cash * fS2;
            var pl2 = lg2.pl * fL2 + sh2.pl * fS2;
            var near = lg2.expiry < sh2.expiry ? lg2.expiry : sh2.expiry;
            var far = lg2.expiry < sh2.expiry ? sh2.expiry : lg2.expiry;
            var isCal = sh2.strike === lg2.strike;
            var stype = isCal ? 'Calendar' : 'Diagonal';
            var side2 = oc < 0 ? 'Long' : 'Short';
            var mkt = isCal
              ? lg2.underlying + ' ' + fmtK(lg2.strike) + lg2.kind[0] + ' ' + near.slice(5) + '/' + far.slice(5) + ' CAL'
              : lg2.underlying + ' ' + fmtK(lg2.strike) + '/' + fmtK(sh2.strike) + lg2.kind[0] + ' ' + near.slice(5) + '/' + far.slice(5) + ' DIAG';
            trades.push({
              account: lg2.account, side: side2, is_spread: true, spread_type: stype,
              buy_sell: side2 === 'Long' ? 'BUY' : 'SELL',
              entry_name: stype, exit_name: (lg2.reason || sh2.reason) || 'Close ' + stype,
              exit_reason: lg2.reason || sh2.reason,
              market: mkt, underlying: lg2.underlying, option_kind: lg2.kind,
              entry_date: lg2.entry_date, exit_date: lg2.exit_date,
              entry_price: n2 ? oc / n2 : 0, exit_price: n2 ? cc / n2 : 0,
              size: n2, trade_pl: r2(pl2), bars_held: days(lg2.entry_date, lg2.exit_date),
              expiry: near, far_expiry: far,
              low_strike: Math.min(lg2.strike, sh2.strike), high_strike: Math.max(lg2.strike, sh2.strike),
              long_strike: lg2.strike, short_strike: sh2.strike, width: 0,
              strike: null, entry_cash: r2(oc)
            });
            lg2.open_cash *= (1 - fL2); lg2.close_cash *= (1 - fL2); lg2.pl *= (1 - fL2); lg2.size -= n2;
            sh2.open_cash *= (1 - fS2); sh2.close_cash *= (1 - fS2); sh2.pl *= (1 - fS2); sh2.size -= n2;
            if (lg2.size <= EPS) break;
          }
        }
      }
      var rest2 = pLongs.concat(pShorts);
      for (var c2 = 0; c2 < rest2.length; c2++) {
        if (rest2[c2].size > EPS) {
          var k3 = [rest2[c2].account, rest2[c2].underlying, rest2[c2].kind, rest2[c2].exit_date].join('|');
          (pool3[k3] = pool3[k3] || []).push(rest2[c2]);
        }
      }
    }
    // ---- stage 3: opened on DIFFERENT days but closed together — long far-dated + short near-dated
    // (e.g. LEAPS bought first, short call sold against it later = poor man's covered call)
    var byEntry = function (a, b) { return a.entry_date < b.entry_date ? -1 : (a.entry_date > b.entry_date ? 1 : 0); };
    for (k in pool3) {
      var q3 = pool3[k];
      var tL = q3.filter(function (x) { return x.side === 'Long' && x.size > EPS; }).sort(byEntry);
      var tS = q3.filter(function (x) { return x.side === 'Short' && x.size > EPS; }).sort(byEntry);
      for (var p3 = 0; p3 < 2; p3++) {
        for (var a3 = 0; a3 < tL.length; a3++) {
          var lg3 = tL[a3];
          if (lg3.size <= EPS) continue;
          for (var b3 = 0; b3 < tS.length; b3++) {
            var sh3 = tS[b3];
            if (sh3.size <= EPS || !(sh3.expiry < lg3.expiry)) continue;
            if (p3 === 0 && sh3.strike !== lg3.strike) continue;
            var n3 = Math.min(lg3.size, sh3.size), fL3 = n3 / lg3.size, fS3 = n3 / sh3.size;
            var oc3 = lg3.open_cash * fL3 + sh3.open_cash * fS3;
            var cc3 = lg3.close_cash * fL3 + sh3.close_cash * fS3;
            var pl3 = lg3.pl * fL3 + sh3.pl * fS3;
            var ent3 = lg3.entry_date < sh3.entry_date ? lg3.entry_date : sh3.entry_date;
            var isCal3 = sh3.strike === lg3.strike, st3 = isCal3 ? 'Calendar' : 'Diagonal';
            var sd3 = oc3 < 0 ? 'Long' : 'Short';
            var mk3 = isCal3
              ? lg3.underlying + ' ' + fmtK(lg3.strike) + lg3.kind[0] + ' ' + sh3.expiry.slice(5) + '/' + lg3.expiry.slice(5) + ' CAL'
              : lg3.underlying + ' ' + fmtK(lg3.strike) + '/' + fmtK(sh3.strike) + lg3.kind[0] + ' ' + sh3.expiry.slice(5) + '/' + lg3.expiry.slice(5) + ' DIAG';
            trades.push({
              account: lg3.account, side: sd3, is_spread: true, spread_type: st3,
              buy_sell: sd3 === 'Long' ? 'BUY' : 'SELL',
              entry_name: st3, exit_name: (lg3.reason || sh3.reason) || 'Close ' + st3,
              exit_reason: lg3.reason || sh3.reason,
              market: mk3, underlying: lg3.underlying, option_kind: lg3.kind,
              entry_date: ent3, exit_date: lg3.exit_date,
              entry_price: n3 ? oc3 / n3 : 0, exit_price: n3 ? cc3 / n3 : 0,
              size: n3, trade_pl: r2(pl3), bars_held: days(ent3, lg3.exit_date),
              expiry: sh3.expiry, far_expiry: lg3.expiry,
              low_strike: Math.min(lg3.strike, sh3.strike), high_strike: Math.max(lg3.strike, sh3.strike),
              long_strike: lg3.strike, short_strike: sh3.strike, width: 0,
              strike: null, entry_cash: r2(oc3)
            });
            lg3.open_cash *= (1 - fL3); lg3.close_cash *= (1 - fL3); lg3.pl *= (1 - fL3); lg3.size -= n3;
            sh3.open_cash *= (1 - fS3); sh3.close_cash *= (1 - fS3); sh3.pl *= (1 - fS3); sh3.size -= n3;
            if (lg3.size <= EPS) break;
          }
        }
      }
      var rest3 = tL.concat(tS);
      for (var c3 = 0; c3 < rest3.length; c3++) { if (rest3[c3].size > EPS) trades.push(singleTrade(rest3[c3])); }
    }
    return trades;
  }
  function fmtK(n) { return String(n); }

  function combineOpen(openLots) {
    var groups = {}, calPool = {}, pool3 = {}, k, i;
    for (i = 0; i < openLots.length; i++) {
      var L = openLots[i];
      k = [L.account, L.underlying, L.expiry, L.kind, L.date].join('|');
      (groups[k] = groups[k] || []).push(L);
    }
    var out = [];
    for (k in groups) {
      var g = groups[k];
      var longs = g.filter(function (x) { return x.qty > 0; });
      var shorts = g.filter(function (x) { return x.qty < 0; });
      var oc0 = [];
      for (var ci = 0; ci < longs.length; ci++) for (var cj = 0; cj < shorts.length; cj++)
        oc0.push([ci, cj, Math.abs(longs[ci].strike - shorts[cj].strike)]);
      oc0.sort(function (x, y) { return x[2] - y[2] || x[0] - y[0] || x[1] - y[1]; });
      for (var cc = 0; cc < oc0.length; cc++) {
        var lg = longs[oc0[cc][0]], sh = shorts[oc0[cc][1]];
        if (lg.qty <= EPS || -sh.qty <= EPS) continue;
        var n0 = Math.min(lg.qty, -sh.qty), f0L = n0 / lg.qty, f0S = n0 / (-sh.qty);
        var low = Math.min(lg.strike, sh.strike), high = Math.max(lg.strike, sh.strike);
        out.push({ account: lg.account, is_spread: true,
          spread_type: spreadName(lg.kind, lg.strike, sh.strike),
          description: lg.underlying + ' ' + fmtK(low) + '/' + fmtK(high) + lg.kind[0] + ' ' + lg.expiry,
          underlying: lg.underlying, contracts: n0,
          opened: lg.date, cash_basis: r2(lg.cash * f0L + sh.cash * f0S) });
        lg.cash *= (1 - f0L); lg.qty -= n0; sh.cash *= (1 - f0S); sh.qty += n0;
      }
      var rest = longs.concat(shorts);
      for (i = 0; i < rest.length; i++) {
        if (Math.abs(rest[i].qty) > EPS) {
          var ck = [rest[i].account, rest[i].underlying, rest[i].kind, rest[i].date].join('|');
          (calPool[ck] = calPool[ck] || []).push(rest[i]);
        }
      }
    }
    // stage 2: open calendars/diagonals — opposite sides, different expiries, opened same day
    for (k in calPool) {
      var pool = calPool[k];
      var pLongs = pool.filter(function (x) { return x.qty > EPS; });
      var pShorts = pool.filter(function (x) { return x.qty < -EPS; });
      for (var pass = 0; pass < 2; pass++) {
        for (var a2 = 0; a2 < pLongs.length; a2++) {
          var lg2 = pLongs[a2];
          if (lg2.qty <= EPS) continue;
          for (var b2 = 0; b2 < pShorts.length; b2++) {
            var sh2 = pShorts[b2];
            if (-sh2.qty <= EPS || sh2.expiry === lg2.expiry) continue;
            if (pass === 0 && sh2.strike !== lg2.strike) continue;
            var n2 = Math.min(lg2.qty, -sh2.qty), fL2 = n2 / lg2.qty, fS2 = n2 / (-sh2.qty);
            var near = lg2.expiry < sh2.expiry ? lg2.expiry : sh2.expiry;
            var far = lg2.expiry < sh2.expiry ? sh2.expiry : lg2.expiry;
            var isCal = sh2.strike === lg2.strike;
            var desc = isCal
              ? lg2.underlying + ' ' + fmtK(lg2.strike) + lg2.kind[0] + ' ' + near + '/' + far + ' CAL'
              : lg2.underlying + ' ' + fmtK(lg2.strike) + '/' + fmtK(sh2.strike) + lg2.kind[0] + ' ' + near + '/' + far + ' DIAG';
            out.push({ account: lg2.account, is_spread: true, spread_type: isCal ? 'Calendar' : 'Diagonal',
              description: desc, underlying: lg2.underlying, contracts: n2,
              opened: lg2.date, cash_basis: r2(lg2.cash * fL2 + sh2.cash * fS2) });
            lg2.cash *= (1 - fL2); lg2.qty -= n2;
            sh2.cash *= (1 - fS2); sh2.qty += n2;
            if (lg2.qty <= EPS) break;
          }
        }
      }
      var rest2 = pLongs.concat(pShorts);
      for (var c2 = 0; c2 < rest2.length; c2++) {
        if (Math.abs(rest2[c2].qty) > EPS) {
          var k3 = [rest2[c2].account, rest2[c2].underlying, rest2[c2].kind].join('|');
          (pool3[k3] = pool3[k3] || []).push(rest2[c2]);
        }
      }
    }
    // stage 3 (open): long far-dated + short near-dated on the same underlying, opened on different days
    var byDate = function (a, b) { return a.date < b.date ? -1 : (a.date > b.date ? 1 : 0); };
    for (k in pool3) {
      var q3 = pool3[k];
      var tL = q3.filter(function (x) { return x.qty > EPS; }).sort(byDate);
      var tS = q3.filter(function (x) { return x.qty < -EPS; }).sort(byDate);
      for (var p3 = 0; p3 < 2; p3++) {
        for (var a3 = 0; a3 < tL.length; a3++) {
          var lg3 = tL[a3];
          if (lg3.qty <= EPS) continue;
          for (var b3 = 0; b3 < tS.length; b3++) {
            var sh3 = tS[b3];
            if (-sh3.qty <= EPS || !(sh3.expiry < lg3.expiry)) continue;
            if (p3 === 0 && sh3.strike !== lg3.strike) continue;
            var n3 = Math.min(lg3.qty, -sh3.qty), fL3 = n3 / lg3.qty, fS3 = n3 / (-sh3.qty);
            var isCal3 = sh3.strike === lg3.strike;
            var desc3 = isCal3
              ? lg3.underlying + ' ' + fmtK(lg3.strike) + lg3.kind[0] + ' ' + sh3.expiry + '/' + lg3.expiry + ' CAL'
              : lg3.underlying + ' ' + fmtK(lg3.strike) + '/' + fmtK(sh3.strike) + lg3.kind[0] + ' ' + sh3.expiry + '/' + lg3.expiry + ' DIAG';
            out.push({ account: lg3.account, is_spread: true, spread_type: isCal3 ? 'Calendar' : 'Diagonal',
              description: desc3, underlying: lg3.underlying, contracts: n3,
              opened: lg3.date < sh3.date ? lg3.date : sh3.date,
              cash_basis: r2(lg3.cash * fL3 + sh3.cash * fS3) });
            lg3.cash *= (1 - fL3); lg3.qty -= n3;
            sh3.cash *= (1 - fS3); sh3.qty += n3;
            if (lg3.qty <= EPS) break;
          }
        }
      }
      var rest3 = tL.concat(tS);
      for (var c3 = 0; c3 < rest3.length; c3++) {
        var L3 = rest3[c3];
        if (Math.abs(L3.qty) > EPS) {
          out.push({ account: L3.account, is_spread: false, spread_type: '',
            description: L3.ticker, underlying: L3.underlying, contracts: Math.abs(L3.qty),
            opened: L3.date, cash_basis: r2(L3.cash) });
        }
      }
    }
    return out;
  }

  // Build for one account. today/year default to live values.
  function buildTrades(activities, account, opts) {
    opts = opts || {};
    var today = opts.today || new Date().toISOString().slice(0, 10);
    var year = opts.year == null ? today.slice(0, 4) : opts.year; // '' keeps every year
    var rl = realizedLegs(activities, account, today, year);
    var order = function (x) { return [x.date, x.ticker, x.why]; };
    var leftOut = rl.leftOut.concat(doubtfulFills(activities, account, year)).sort(function (x, y) {
      var a = order(x), b = order(y);
      for (var i = 0; i < a.length; i++) if (a[i] !== b[i]) return a[i] < b[i] ? -1 : 1;
      return 0;
    });
    // Round trips pair among themselves and come last, so no other trade's note key changes.
    return { trades: combineSpreads(rl.legTrades).concat(combineSpreads(rl.roundTrips)), openPositions: combineOpen(rl.openLots.map(function (o) { return Object.assign({}, o); })), legs: rl.legTrades, openLots: rl.openLots, leftOut: leftOut };
  }

  var api = { buildTrades: buildTrades, normalize: normalize };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.OptionsEngine = api;
})(typeof window !== 'undefined' ? window : globalThis);
