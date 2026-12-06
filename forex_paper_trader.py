#!/usr/bin/env python3
"""
India Forex 2-Week Multi-Account Paper Trading Engine (4 x ₹1,00,000 = ₹4,00,000 Total).
Accounts:
  1. INTRADAY_ORB  (₹1,00,000) - 09:00-09:45 IST Opening Range Breakout/Breakdown (Auto square-off 16:50 IST)
  2. SCALP_15M     (₹1,00,000) - Fast 15m Momentum / EMA20 Pullback (Auto square-off 16:50 IST)
  3. SWING_1H_1D   (₹1,00,000) - Positional 1H+1D Trend with 3-Stage Alpha Trailing SL
  4. OPTIONS       (₹1,00,000) - Defined-Risk NSE Currency Option Spreads (Bull Call / Bear Put / Iron Condor)

Includes Offline Gap Catch-Up so SL/TP/Square-Offs are replayed accurately even if the PC was turned off.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import json
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT_DIR = Path(__file__).resolve().parent
STATE_FILE = ROOT_DIR / "state" / "portfolio_state.json"
REPORTS_DIR = ROOT_DIR / "reports"

if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

import market_data as md  # noqa: E402
import portfolio_render as pr  # noqa: E402

ACCOUNT_NAMES = ["INTRADAY_ORB", "SCALP_15M", "SWING_1H_1D", "OPTIONS"]
STARTING_PER_ACCOUNT = 100_000.0
CAMPAIGN_DAYS = 14
MAX_MARGIN_UTIL = 0.65
BASE_RISK_PCT = 1.0
MAX_CONCURRENT_PER_ACCT = 2


def _new_account() -> Dict[str, Any]:
    return {
        "starting_capital": STARTING_PER_ACCOUNT,
        "equity": STARTING_PER_ACCOUNT,
        "cash_inr": STARTING_PER_ACCOUNT,
        "margin_used_inr": 0.0,
        "realized_pnl_inr": 0.0,
        "unrealized_pnl_inr": 0.0,
        "total_fees_inr": 0.0,
        "peak_equity": STARTING_PER_ACCOUNT,
        "max_drawdown_pct": 0.0,
        "wins": 0,
        "losses": 0,
    }


def new_initial_state() -> Dict[str, Any]:
    t = md.now_ist()
    t_str = md.fmt_ist(t)
    end_dt = t + dt.timedelta(days=CAMPAIGN_DAYS - 1)
    total_cap = STARTING_PER_ACCOUNT * len(ACCOUNT_NAMES)
    return {
        "started_at_ist": t_str,
        "start_date_ist": t.strftime("%Y-%m-%d"),
        "end_date_ist": end_dt.strftime("%Y-%m-%d"),
        "duration_days": CAMPAIGN_DAYS,
        "day_number": 1,
        "campaign_completed": False,
        "last_updated_ist": t_str,
        "last_updated_ts": int(t.timestamp()),
        "starting_capital": total_cap,
        "equity": total_cap,
        "cash_inr": total_cap,
        "margin_used_inr": 0.0,
        "realized_pnl_inr": 0.0,
        "unrealized_pnl_inr": 0.0,
        "total_fees_inr": 0.0,
        "peak_equity": total_cap,
        "max_drawdown_pct": 0.0,
        "wins": 0,
        "losses": 0,
        "macro_regime": "INITIALIZING",
        "shock_mode": False,
        "india_vix": 15.0,
        "accounts": {name: _new_account() for name in ACCOUNT_NAMES},
        "open_trades": [],
        "closed_trades": [],
        "equity_history": [{"time_ist": t_str, "equity": total_cap}],
        "decision_logs": [
            {
                "time_ist": t_str,
                "message": (
                    f"Initialized 2-Week India Forex Paper Portfolio (4 x ₹1,00,000 = ₹4,00,000) "
                    f"from {t.strftime('%Y-%m-%d')} to {end_dt.strftime('%Y-%m-%d')}."
                ),
            }
        ],
    }


def load_state(reset: bool = False) -> Dict[str, Any]:
    if not reset and STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    st = new_initial_state()
    save_state(st)
    return st


def save_state(state: Dict[str, Any]) -> None:
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE_FILE.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(STATE_FILE)


def add_log(state: Dict[str, Any], msg: str, t_str: str) -> None:
    logs = state.setdefault("decision_logs", [])
    if logs and logs[-1].get("message") == msg:
        logs[-1]["time_ist"] = t_str
        return
    logs.append({"time_ist": t_str, "message": msg})
    state["decision_logs"] = logs[-100:]


def _recalc_totals(state: Dict[str, Any], t_dt: dt.datetime) -> None:
    start_d = dt.date.fromisoformat(state["start_date_ist"])
    end_d = dt.date.fromisoformat(state["end_date_ist"])
    cur_d = t_dt.date()
    state["day_number"] = min(CAMPAIGN_DAYS, max(1, (cur_d - start_d).days + 1))
    state["campaign_completed"] = cur_d > end_d

    accts = state["accounts"]
    for name, a in accts.items():
        open_for_acct = [tr for tr in state["open_trades"] if tr["account"] == name]
        a["margin_used_inr"] = round(sum(tr["margin_locked_inr"] for tr in open_for_acct), 2)
        a["unrealized_pnl_inr"] = round(sum(tr["unrealized_pnl_inr"] for tr in open_for_acct), 2)
        a["equity"] = round(a["cash_inr"] + a["margin_used_inr"] + a["unrealized_pnl_inr"], 2)
        a["peak_equity"] = max(a["peak_equity"], a["equity"])
        if a["peak_equity"] > 0:
            dd = ((a["peak_equity"] - a["equity"]) / a["peak_equity"]) * 100.0
            a["max_drawdown_pct"] = round(max(a["max_drawdown_pct"], dd), 2)

    state["cash_inr"] = round(sum(a["cash_inr"] for a in accts.values()), 2)
    state["margin_used_inr"] = round(sum(a["margin_used_inr"] for a in accts.values()), 2)
    state["realized_pnl_inr"] = round(sum(a["realized_pnl_inr"] for a in accts.values()), 2)
    state["unrealized_pnl_inr"] = round(sum(a["unrealized_pnl_inr"] for a in accts.values()), 2)
    state["total_fees_inr"] = round(sum(a["total_fees_inr"] for a in accts.values()), 2)
    state["equity"] = round(sum(a["equity"] for a in accts.values()), 2)
    state["wins"] = sum(a["wins"] for a in accts.values())
    state["losses"] = sum(a["losses"] for a in accts.values())
    state["peak_equity"] = max(state["peak_equity"], state["equity"])
    if state["peak_equity"] > 0:
        dd_tot = ((state["peak_equity"] - state["equity"]) / state["peak_equity"]) * 100.0
        state["max_drawdown_pct"] = round(max(state["max_drawdown_pct"], dd_tot), 2)

    t_str = md.fmt_ist(t_dt)
    state["last_updated_ist"] = t_str
    state["last_updated_ts"] = int(t_dt.timestamp())

    hist = state.setdefault("equity_history", [])
    if not hist or hist[-1]["time_ist"] != t_str:
        hist.append({"time_ist": t_str, "equity": state["equity"]})
        state["equity_history"] = hist[-250:]


def _calc_trade_pnl(trade: Dict[str, Any], live_spot: float, eval_dt: dt.datetime, india_vix: float, lots: int) -> tuple[float, float]:
    if trade["account"] == "OPTIONS":
        curr_val = md.price_option_spread(trade["legs"], live_spot, eval_dt, india_vix)
        pnl = (curr_val - trade["entry_price"]) * 1000.0 * lots
        return round(pnl, 2), curr_val
    diff = (live_spot - trade["entry_price"]) if trade["side"] == "LONG" else (trade["entry_price"] - live_spot)
    return round(diff * 1000.0 * lots, 2), live_spot


def _close_trade_lots(
    state: Dict[str, Any],
    trade: Dict[str, Any],
    exit_spot: float,
    lots_to_close: int,
    reason: str,
    eval_dt: dt.datetime,
    india_vix: float,
) -> None:
    acct = state["accounts"][trade["account"]]
    rem = trade["remaining_lots"]
    lots_to_close = min(rem, max(1, lots_to_close))

    gross_pnl, exit_mark = _calc_trade_pnl(trade, exit_spot, eval_dt, india_vix, lots_to_close)
    exit_fee = round(24.0 + lots_to_close * 2.0, 2)
    if trade["account"] == "OPTIONS":
        exit_fee = round(40.0 + lots_to_close * 2.0, 2)

    rel_margin = round(trade["margin_locked_inr"] * (lots_to_close / rem), 2)
    trade["margin_locked_inr"] = round(trade["margin_locked_inr"] - rel_margin, 2)
    trade["remaining_lots"] = rem - lots_to_close

    acct["cash_inr"] = round(acct["cash_inr"] + rel_margin + gross_pnl - exit_fee, 2)
    acct["realized_pnl_inr"] = round(acct["realized_pnl_inr"] + gross_pnl, 2)
    acct["total_fees_inr"] = round(acct["total_fees_inr"] + exit_fee, 2)

    net_pnl = round(gross_pnl - exit_fee, 2)
    if net_pnl > 0:
        acct["wins"] += 1
    elif net_pnl < 0:
        acct["losses"] += 1

    t_str = md.fmt_ist(eval_dt)
    state.setdefault("closed_trades", []).append(
        {
            "id": trade["id"],
            "account": trade["account"],
            "pair": trade["pair"],
            "instrument": trade["instrument"],
            "side": trade["side"],
            "lots": lots_to_close,
            "entry_price": trade["entry_price"],
            "exit_price": exit_mark,
            "entry_spot": trade.get("entry_spot", trade["entry_price"]),
            "exit_spot": exit_spot,
            "exit_reason": reason,
            "fees_inr": exit_fee,
            "gross_pnl_inr": gross_pnl,
            "net_pnl_inr": net_pnl,
            "opened_at_ist": trade["opened_at_ist"],
            "closed_at_ist": t_str,
        }
    )
    state["closed_trades"] = state["closed_trades"][-120:]
    add_log(
        state,
        f"[{trade['account']}] CLOSED {trade['pair']} {trade['side']} x{lots_to_close} ({reason}) | "
        f"{trade['entry_price']:.4f} -> {exit_mark:.4f} | Net: ₹{net_pnl:+,.2f}",
        t_str,
    )


def manage_open_trades(
    state: Dict[str, Any],
    live_spots: Dict[str, float],
    eval_dt: dt.datetime,
    india_vix: float,
    high_spots: Optional[Dict[str, float]] = None,
    low_spots: Optional[Dict[str, float]] = None,
) -> None:
    if not state.get("open_trades"):
        return

    t_str = md.fmt_ist(eval_dt)
    hm_ist = eval_dt.hour * 60 + eval_dt.minute
    is_intraday_cutoff = (eval_dt.weekday() < 5) and (hm_ist >= 16 * 60 + 50)
    shock_mode = state.get("shock_mode", False)

    still_open: List[Dict[str, Any]] = []
    for tr in state["open_trades"]:
        p = tr["pair"]
        spot = live_spots.get(p)
        if not spot:
            still_open.append(tr)
            continue

        hi = (high_spots or {}).get(p, spot)
        lo = (low_spots or {}).get(p, spot)

        if tr["account"] in ("INTRADAY_ORB", "SCALP_15M") and is_intraday_cutoff and eval_dt.strftime("%Y-%m-%d") >= tr["opened_date_ist"]:
            _close_trade_lots(state, tr, spot, tr["remaining_lots"], "EOD_SQUARE_OFF_1650", eval_dt, india_vix)
            continue

        if tr["account"] == "OPTIONS":
            curr_val = md.price_option_spread(tr["legs"], spot, eval_dt, india_vix)
            tr["live_price"] = curr_val
            tr["live_spot"] = spot
            tr["unrealized_pnl_inr"] = round((curr_val - tr["entry_price"]) * 1000.0 * tr["remaining_lots"], 2)
            # Check SL / T1 / T2 or expiry
            if eval_dt.timestamp() >= tr["expiry_ts"]:
                _close_trade_lots(state, tr, spot, tr["remaining_lots"], "OPTION_EXPIRY", eval_dt, india_vix)
                continue
            if curr_val <= tr["sl_price"]:
                _close_trade_lots(state, tr, spot, tr["remaining_lots"], "STOP_LOSS", eval_dt, india_vix)
                continue
            if not tr.get("t1_hit") and curr_val >= tr["t1_price"] and tr["remaining_lots"] >= 2:
                half = tr["remaining_lots"] // 2
                _close_trade_lots(state, tr, spot, half, "TARGET_1_PARTIAL", eval_dt, india_vix)
                tr["t1_hit"] = True
                tr["sl_price"] = max(tr["sl_price"], tr["entry_price"])
                tr["breakeven_armed"] = True
            if tr["remaining_lots"] > 0 and curr_val >= tr["t2_price"]:
                _close_trade_lots(state, tr, spot, tr["remaining_lots"], "TARGET_2", eval_dt, india_vix)
                continue
            if tr["remaining_lots"] > 0:
                still_open.append(tr)
            continue

        # Futures / Linear FX Trades (INTRADAY_ORB, SCALP_15M, SWING_1H_1D)
        tr["live_price"] = spot
        tr["live_spot"] = spot
        sl_dist = abs(tr["entry_price"] - tr["initial_sl"])
        side = tr["side"]

        if side == "LONG":
            # Conservative SL check first
            if lo <= tr["sl_price"]:
                reason = "BREAKEVEN_STOP" if tr.get("breakeven_armed") and not tr.get("t1_hit") else ("TRAIL_STOP" if tr.get("t1_hit") else "STOP_LOSS")
                _close_trade_lots(state, tr, tr["sl_price"], tr["remaining_lots"], reason, eval_dt, india_vix)
                continue
            # Early Breakeven on Shock (+0.85R) or Normal (+1.0R)
            be_trigger = tr["entry_price"] + sl_dist * (0.85 if shock_mode else 1.0)
            if not tr.get("breakeven_armed") and hi >= be_trigger:
                tr["sl_price"] = max(tr["sl_price"], tr["entry_price"])
                tr["breakeven_armed"] = True
                add_log(state, f"[{tr['account']}] {tr['pair']} LONG armed Breakeven SL @ {tr['sl_price']:.4f}", t_str)
            # T1 Partial Exit (50% @ 1.5R)
            if not tr.get("t1_hit") and hi >= tr["t1_price"]:
                tr["t1_hit"] = True
                tr["sl_price"] = max(tr["sl_price"], tr["entry_price"])
                tr["breakeven_armed"] = True
                if tr["remaining_lots"] >= 2:
                    half = tr["remaining_lots"] // 2
                    _close_trade_lots(state, tr, tr["t1_price"], half, "TARGET_1_PARTIAL", eval_dt, india_vix)
            # 1.3x ATR Trailing Stop after T1
            if tr.get("t1_hit"):
                trail = md.tick_round(spot - tr["atr_trail_dist"], 0.0025)
                tr["sl_price"] = max(tr["sl_price"], trail)
            if tr["remaining_lots"] > 0 and hi >= tr["t2_price"]:
                _close_trade_lots(state, tr, tr["t2_price"], tr["remaining_lots"], "TARGET_2", eval_dt, india_vix)
                continue
        else:
            if hi >= tr["sl_price"]:
                reason = "BREAKEVEN_STOP" if tr.get("breakeven_armed") and not tr.get("t1_hit") else ("TRAIL_STOP" if tr.get("t1_hit") else "STOP_LOSS")
                _close_trade_lots(state, tr, tr["sl_price"], tr["remaining_lots"], reason, eval_dt, india_vix)
                continue
            be_trigger = tr["entry_price"] - sl_dist * (0.85 if shock_mode else 1.0)
            if not tr.get("breakeven_armed") and lo <= be_trigger:
                tr["sl_price"] = min(tr["sl_price"], tr["entry_price"])
                tr["breakeven_armed"] = True
                add_log(state, f"[{tr['account']}] {tr['pair']} SHORT armed Breakeven SL @ {tr['sl_price']:.4f}", t_str)
            if not tr.get("t1_hit") and lo <= tr["t1_price"]:
                tr["t1_hit"] = True
                tr["sl_price"] = min(tr["sl_price"], tr["entry_price"])
                tr["breakeven_armed"] = True
                if tr["remaining_lots"] >= 2:
                    half = tr["remaining_lots"] // 2
                    _close_trade_lots(state, tr, tr["t1_price"], half, "TARGET_1_PARTIAL", eval_dt, india_vix)
            if tr.get("t1_hit"):
                trail = md.tick_round(spot + tr["atr_trail_dist"], 0.0025)
                tr["sl_price"] = min(tr["sl_price"], trail)
            if tr["remaining_lots"] > 0 and lo <= tr["t2_price"]:
                _close_trade_lots(state, tr, tr["t2_price"], tr["remaining_lots"], "TARGET_2", eval_dt, india_vix)
                continue

        if tr["remaining_lots"] > 0:
            upnl, _ = _calc_trade_pnl(tr, spot, eval_dt, india_vix, tr["remaining_lots"])
            tr["unrealized_pnl_inr"] = upnl
            still_open.append(tr)

    state["open_trades"] = still_open


def catch_up_missed_candles(state: Dict[str, Any], india_vix: float) -> None:
    """Replays 15m candles missed while the PC was turned off so SL/TP/Square-Offs stay accurate."""
    if not state.get("open_trades"):
        return
    last_ts = int(state.get("last_updated_ts") or 0)
    now_ts = int(md.now_ist().timestamp())
    if now_ts - last_ts < 900:
        return

    open_pairs = sorted({tr["pair"] for tr in state["open_trades"]})
    candles_by_pair: Dict[str, List[Dict[str, Any]]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=len(open_pairs)) as pool:
        futs = {
            p: pool.submit(md.fetch_yahoo_chart, md.NSE_PAIRS[p]["yahoo_ticker"], "15m", "1mo", md.NSE_PAIRS[p]["nse_scale"])
            for p in open_pairs
        }
        for p, f in futs.items():
            d = f.result()
            candles_by_pair[p] = [c for c in d.get("candles", []) if last_ts < c["ts"] <= now_ts]

    all_ts = sorted({c["ts"] for clist in candles_by_pair.values() for c in clist})
    if not all_ts:
        return

    lookup = {p: {c["ts"]: c for c in clist} for p, clist in candles_by_pair.items()}
    replayed = 0
    for ts in all_ts:
        if not state.get("open_trades"):
            break
        eval_dt = dt.datetime.fromtimestamp(ts, tz=dt.timezone.utc).astimezone(md.IST)
        spots, highs, lows = {}, {}, {}
        for p in open_pairs:
            bar = lookup[p].get(ts)
            if bar:
                spots[p] = md.tick_round(bar["close"], 0.0025)
                highs[p] = md.tick_round(bar["high"], 0.0025)
                lows[p] = md.tick_round(bar["low"], 0.0025)
        if spots:
            manage_open_trades(state, spots, eval_dt, india_vix, highs, lows)
            replayed += 1
    if replayed:
        add_log(state, f"OFFLINE CATCH-UP: Replayed {replayed} missed 15m bars cleanly.", md.fmt_ist(md.now_ist()))


def _open_linear_trade(
    state: Dict[str, Any],
    account_name: str,
    pair: str,
    side: str,
    entry: float,
    sl_dist: float,
    atr_trail_dist: float,
    rr2: float,
    reason: str,
    t_dt: dt.datetime,
) -> bool:
    acct = state["accounts"][account_name]
    open_for_acct = [tr for tr in state["open_trades"] if tr["account"] == account_name]
    if len(open_for_acct) >= MAX_CONCURRENT_PER_ACCT:
        return False
    if any(tr["pair"] == pair for tr in open_for_acct):
        return False

    meta = md.NSE_PAIRS[pair]
    tick = meta["tick_size"]
    sl_dist = max(md.tick_round(sl_dist, tick), tick * 4)
    risk_pct = BASE_RISK_PCT * (0.6 if state.get("shock_mode") else 1.0)
    max_risk_inr = acct["equity"] * (risk_pct / 100.0)
    risk_per_lot = sl_dist * 1000.0
    margin_per_lot = round(entry * 1000.0 * meta["margin_pct"], 2)
    usable_cash = max(0.0, acct["cash_inr"] - acct["starting_capital"] * (1.0 - MAX_MARGIN_UTIL))

    lots_risk = math.floor(max_risk_inr / risk_per_lot) if risk_per_lot > 0 else 0
    lots_cash = math.floor(usable_cash / margin_per_lot) if margin_per_lot > 0 else 0
    lots = min(lots_risk, lots_cash)
    if lots == 0 and lots_cash >= 1 and risk_per_lot <= acct["equity"] * 0.0125:
        lots = 1
    if lots <= 0:
        return False

    entry_fee = round(24.0 + lots * 2.0, 2)
    margin_locked = round(lots * margin_per_lot, 2)
    if margin_locked + entry_fee > acct["cash_inr"]:
        return False

    sl = md.tick_round(entry - sl_dist, tick) if side == "LONG" else md.tick_round(entry + sl_dist, tick)
    t1 = md.tick_round(entry + sl_dist * 1.5, tick) if side == "LONG" else md.tick_round(entry - sl_dist * 1.5, tick)
    t2 = md.tick_round(entry + sl_dist * rr2, tick) if side == "LONG" else md.tick_round(entry - sl_dist * rr2, tick)

    acct["cash_inr"] = round(acct["cash_inr"] - margin_locked - entry_fee, 2)
    acct["total_fees_inr"] = round(acct["total_fees_inr"] + entry_fee, 2)

    t_str = md.fmt_ist(t_dt)
    tr_id = f"FX-{account_name[:3]}-{len(state['open_trades']) + len(state['closed_trades']) + 1:03d}"
    state["open_trades"].append(
        {
            "id": tr_id,
            "account": account_name,
            "pair": pair,
            "instrument": f"{pair} FUT",
            "side": side,
            "lots": lots,
            "remaining_lots": lots,
            "entry_price": entry,
            "entry_spot": entry,
            "live_price": entry,
            "live_spot": entry,
            "initial_sl": sl,
            "sl_price": sl,
            "t1_price": t1,
            "t2_price": t2,
            "atr_trail_dist": round(atr_trail_dist, 4),
            "margin_locked_inr": margin_locked,
            "unrealized_pnl_inr": 0.0,
            "t1_hit": False,
            "breakeven_armed": False,
            "opened_at_ist": t_str,
            "opened_date_ist": t_dt.strftime("%Y-%m-%d"),
            "reason": reason,
        }
    )
    add_log(
        state,
        f"[{account_name}] OPENED {pair} {side} x{lots} @ {entry:.4f} | SL {sl:.4f} | T1 {t1:.4f} | T2 {t2:.4f} ({reason})",
        t_str,
    )
    return True


def _open_options_trade(
    state: Dict[str, Any],
    pair: str,
    bias: str,
    spot: float,
    atr_1d: float,
    pivots: Dict[str, float],
    india_vix: float,
    t_dt: dt.datetime,
) -> bool:
    acct = state["accounts"]["OPTIONS"]
    open_opts = [tr for tr in state["open_trades"] if tr["account"] == "OPTIONS"]
    if len(open_opts) >= MAX_CONCURRENT_PER_ACCT or any(tr["pair"] == pair for tr in open_opts):
        return False

    step = 0.25
    atm = md.round_strike(spot, step)
    wing = max(step, md.round_strike(atr_1d * 1.4, step))
    expiry_dt = t_dt + dt.timedelta(days=7)
    exp_ts = int(expiry_dt.timestamp())

    if bias == "BULLISH":
        strategy = "BULL_CALL_SPREAD"
        legs = [
            {"side": "BUY", "type": "CE", "strike": atm, "expiry_ts": exp_ts},
            {"side": "SELL", "type": "CE", "strike": md.round_strike(atm + wing, step), "expiry_ts": exp_ts},
        ]
    elif bias == "BEARISH":
        strategy = "BEAR_PUT_SPREAD"
        legs = [
            {"side": "BUY", "type": "PE", "strike": atm, "expiry_ts": exp_ts},
            {"side": "SELL", "type": "PE", "strike": md.round_strike(atm - wing, step), "expiry_ts": exp_ts},
        ]
    else:
        strategy = "IRON_CONDOR"
        sp = md.round_strike(pivots["s1"], step)
        sc = md.round_strike(pivots["r1"], step)
        legs = [
            {"side": "SELL", "type": "PE", "strike": sp, "expiry_ts": exp_ts},
            {"side": "BUY", "type": "PE", "strike": md.round_strike(sp - step * 2, step), "expiry_ts": exp_ts},
            {"side": "SELL", "type": "CE", "strike": sc, "expiry_ts": exp_ts},
            {"side": "BUY", "type": "CE", "strike": md.round_strike(sc + step * 2, step), "expiry_ts": exp_ts},
        ]

    entry_val = md.price_option_spread(legs, spot, t_dt, india_vix)
    if strategy in ("BULL_CALL_SPREAD", "BEAR_PUT_SPREAD"):
        if entry_val <= 0.02:
            return False
        max_risk_per_lot = entry_val * 1000.0
        margin_per_lot = max_risk_per_lot
        sl_price = md.tick_round(entry_val * 0.55, 0.0025)
        t1_price = md.tick_round(entry_val * 1.45, 0.0025)
        t2_price = md.tick_round(entry_val * 1.95, 0.0025)
        side_label = "DEBIT_SPREAD"
    else:
        credit = abs(min(0.0, entry_val))
        if credit <= 0.015:
            return False
        max_risk_per_lot = max(200.0, (step * 2 - credit) * 1000.0)
        margin_per_lot = max_risk_per_lot
        sl_price = round(entry_val - (max_risk_per_lot / 1000.0) * 0.65, 4)
        t1_price = round(entry_val * 0.55, 4)
        t2_price = round(entry_val * 0.20, 4)
        side_label = "IRON_CONDOR"

    risk_pct = BASE_RISK_PCT * (0.6 if state.get("shock_mode") else 1.0)
    max_risk_inr = acct["equity"] * (risk_pct / 100.0)
    usable_cash = max(0.0, acct["cash_inr"] - acct["starting_capital"] * (1.0 - MAX_MARGIN_UTIL))
    lots = min(math.floor(max_risk_inr / max_risk_per_lot), math.floor(usable_cash / margin_per_lot))
    if lots == 0 and usable_cash >= margin_per_lot and max_risk_per_lot <= acct["equity"] * 0.0135:
        lots = 1
    if lots <= 0:
        return False

    entry_fee = round(40.0 + lots * 2.0, 2)
    margin_locked = round(lots * margin_per_lot, 2)
    if margin_locked + entry_fee > acct["cash_inr"]:
        return False

    acct["cash_inr"] = round(acct["cash_inr"] - margin_locked - entry_fee, 2)
    acct["total_fees_inr"] = round(acct["total_fees_inr"] + entry_fee, 2)

    t_str = md.fmt_ist(t_dt)
    leg_desc = " / ".join(f"{lg['side']} {lg['strike']:.2f}{lg['type']}" for lg in legs)
    tr_id = f"FX-OPT-{len(state['open_trades']) + len(state['closed_trades']) + 1:03d}"
    state["open_trades"].append(
        {
            "id": tr_id,
            "account": "OPTIONS",
            "pair": pair,
            "instrument": f"{pair} {strategy}",
            "side": side_label,
            "lots": lots,
            "remaining_lots": lots,
            "entry_price": entry_val,
            "entry_spot": spot,
            "live_price": entry_val,
            "live_spot": spot,
            "initial_sl": sl_price,
            "sl_price": sl_price,
            "t1_price": t1_price,
            "t2_price": t2_price,
            "margin_locked_inr": margin_locked,
            "unrealized_pnl_inr": 0.0,
            "legs": legs,
            "expiry_ts": exp_ts,
            "t1_hit": False,
            "breakeven_armed": False,
            "opened_at_ist": t_str,
            "opened_date_ist": t_dt.strftime("%Y-%m-%d"),
            "reason": leg_desc,
        }
    )
    add_log(state, f"[OPTIONS] OPENED {pair} {strategy} x{lots} @ {entry_val:.4f} ({leg_desc})", t_str)
    return True


def evaluate_and_trade(state: Dict[str, Any], allow_new_entries: bool = True) -> Dict[str, Any]:
    t_dt = md.now_ist()
    t_str = md.fmt_ist(t_dt)

    macro = md.fetch_macro_snapshot()
    inds = macro["indicators"]
    state["shock_mode"] = macro["shock_mode"]
    india_vix = float(inds.get("INDIAVIX", {}).get("price") or 15.0)
    state["india_vix"] = india_vix
    dxy_p = inds.get("DXY", {}).get("price") or 0.0
    dxy_c = inds.get("DXY", {}).get("day_chg_pct") or 0.0
    brent_c = inds.get("BRENT", {}).get("day_chg_pct") or 0.0
    state["macro_regime"] = (
        f"{'SHOCK' if macro['shock_mode'] else 'NORMAL'} | DXY {dxy_p} ({dxy_c:+.2f}%) | "
        f"Brent {brent_c:+.2f}% | IndiaVIX {india_vix:.2f}"
    )

    # 1. Replay missed candles if PC was off
    catch_up_missed_candles(state, india_vix)

    # 2. Live Mark-to-Market on open trades
    live_spots = md.fetch_live_fx_prices()
    if live_spots:
        manage_open_trades(state, live_spots, t_dt, india_vix)

    # 3. Check if within 2-week campaign & NSE Forex hours for new entries
    if state.get("campaign_completed"):
        add_log(state, "2-WEEK CAMPAIGN COMPLETED: No new entries opened.", t_str)
        _recalc_totals(state, t_dt)
        save_state(state)
        return state

    if not allow_new_entries or not md.is_nse_fx_open(t_dt):
        if not md.is_nse_fx_open(t_dt):
            add_log(state, "NSE Currency Market CLOSED (Mon-Fri 09:00-17:00 IST) — holding overnight Swing/Options safely.", t_str)
        _recalc_totals(state, t_dt)
        save_state(state)
        return state

    hm = t_dt.hour * 60 + t_dt.minute
    intraday_entry_ok = 9 * 60 + 45 <= hm < 16 * 60 + 15
    shock = state["shock_mode"]

    # 4. Scan all 4 NSE pairs concurrently
    pair_list = list(md.NSE_PAIRS.keys())
    pair_charts: Dict[str, Dict[str, Any]] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        futs = {}
        for p in pair_list:
            meta = md.NSE_PAIRS[p]
            futs[(p, "15m")] = pool.submit(md.fetch_yahoo_chart, meta["yahoo_ticker"], "15m", "5d", meta["nse_scale"])
            futs[(p, "1h")] = pool.submit(md.fetch_yahoo_chart, meta["yahoo_ticker"], "1h", "1mo", meta["nse_scale"])
            futs[(p, "1d")] = pool.submit(md.fetch_yahoo_chart, meta["yahoo_ticker"], "1d", "6mo", meta["nse_scale"])
        for (p, tf), fut in futs.items():
            pair_charts.setdefault(p, {})[tf] = fut.result().get("candles", [])

    for p in pair_list:
        c15m = pair_charts[p].get("15m", [])
        c1h = pair_charts[p].get("1h", [])
        c1d = pair_charts[p].get("1d", [])
        if len(c15m) < 25 or len(c1h) < 55 or len(c1d) < 25:
            continue

        spot = live_spots.get(p) or md.tick_round(c15m[-1]["close"], 0.0025)
        closes_15m = [c["close"] for c in c15m]
        closes_1h = [c["close"] for c in c1h]
        closes_1d = [c["close"] for c in c1d]

        ema20_15m = md.calc_ema(closes_15m, 20)
        rsi_15m = md.calc_wilder_rsi(closes_15m, 14)
        atr_15m = md.calc_atr(c15m, 14) or (spot * 0.0012)

        ema20_1h = md.calc_ema(closes_1h, 20)
        ema50_1h = md.calc_ema(closes_1h, 50)
        rsi_1h = md.calc_wilder_rsi(closes_1h, 14)
        atr_1h = md.calc_atr(c1h, 14) or (spot * 0.0025)
        macd_h = md.calc_macd_hist(closes_1h)

        ema20_1d = md.calc_ema(closes_1d, 20)
        atr_1d = md.calc_atr(c1d, 14) or (atr_1h * 2.5)
        prev_d = c1d[-2]
        piv = (prev_d["high"] + prev_d["low"] + prev_d["close"]) / 3.0
        pivots = {"r1": 2 * piv - prev_d["low"], "s1": 2 * piv - prev_d["high"]}

        # A) INTRADAY_ORB (after 09:45 IST, before 16:15 IST)
        if intraday_entry_ok:
            today_str = t_dt.strftime("%Y-%m-%d")
            today_15m = [c for c in c15m if c["time_ist"].startswith(today_str) and c["time_ist"] >= f"{today_str} 09:00"]
            if len(today_15m) >= 4:
                orb_bars = today_15m[:3]
                orb_hi = max(c["high"] for c in orb_bars)
                orb_lo = min(c["low"] for c in orb_bars)
                if spot > orb_hi and ema20_1h and spot > ema20_1h and (rsi_15m or 50) <= 73:
                    _open_linear_trade(
                        state, "INTRADAY_ORB", p, "LONG", spot,
                        atr_15m * (1.5 if shock else 1.2), atr_15m * 1.2, 2.5,
                        f"ORB Breakout > {orb_hi:.4f} + 1H EMA20", t_dt,
                    )
                elif spot < orb_lo and ema20_1h and spot < ema20_1h and (rsi_15m or 50) >= 27:
                    _open_linear_trade(
                        state, "INTRADAY_ORB", p, "SHORT", spot,
                        atr_15m * (1.5 if shock else 1.2), atr_15m * 1.2, 2.5,
                        f"ORB Breakdown < {orb_lo:.4f} + 1H EMA20", t_dt,
                    )

            # B) SCALP_15M
            if ema20_15m and ema20_1h and rsi_15m is not None:
                dist = abs(spot - ema20_15m) / ema20_15m * 100.0
                if spot > ema20_1h and spot > ema20_15m and 48.0 <= rsi_15m <= 68.0 and dist <= 0.25:
                    _open_linear_trade(
                        state, "SCALP_15M", p, "LONG", spot,
                        atr_15m * (1.45 if shock else 1.15), atr_15m * 1.1, 2.2,
                        f"15m Momentum EMA20 Pullback (RSI {rsi_15m:.1f})", t_dt,
                    )
                elif spot < ema20_1h and spot < ema20_15m and 32.0 <= rsi_15m <= 52.0 and dist <= 0.25:
                    _open_linear_trade(
                        state, "SCALP_15M", p, "SHORT", spot,
                        atr_15m * (1.45 if shock else 1.15), atr_15m * 1.1, 2.2,
                        f"15m Momentum EMA20 Breakdown (RSI {rsi_15m:.1f})", t_dt,
                    )

        # C) SWING_1H_1D
        bull_pts = sum([
            bool(ema20_1h and spot > ema20_1h),
            bool(ema20_1h and ema50_1h and ema20_1h > ema50_1h),
            bool(ema20_1d and spot > ema20_1d),
            bool(macd_h is not None and macd_h > 0),
        ])
        bear_pts = sum([
            bool(ema20_1h and spot < ema20_1h),
            bool(ema20_1h and ema50_1h and ema20_1h < ema50_1h),
            bool(ema20_1d and spot < ema20_1d),
            bool(macd_h is not None and macd_h < 0),
        ])
        bias = "BULLISH" if bull_pts >= 3 else "BEARISH" if bear_pts >= 3 else "NEUTRAL"
        if rsi_1h and 27.0 <= rsi_1h <= 73.0:
            if bias == "BULLISH":
                _open_linear_trade(
                    state, "SWING_1H_1D", p, "LONG", spot,
                    atr_1h * (1.8 if shock else 1.4), atr_1h * 1.3, 2.8,
                    f"1H+1D Trend Long ({bull_pts}/4 aligned)", t_dt,
                )
            elif bias == "BEARISH":
                _open_linear_trade(
                    state, "SWING_1H_1D", p, "SHORT", spot,
                    atr_1h * (1.8 if shock else 1.4), atr_1h * 1.3, 2.8,
                    f"1H+1D Trend Short ({bear_pts}/4 aligned)", t_dt,
                )

        # D) OPTIONS (Defined-Risk Spreads)
        _open_options_trade(state, p, bias, spot, atr_1d, pivots, india_vix, t_dt)

    _recalc_totals(state, t_dt)
    save_state(state)
    return state


def main() -> None:
    parser = argparse.ArgumentParser(description="2-Week 4-Account India Forex Paper Trader")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init", help="Initialize or reset 2-week ₹4,00,000 portfolio")
    sub.add_parser("run", help="Run one catch-up + MTM + entry scan + report render cycle")
    sub.add_parser("status", help="Print current portfolio JSON")

    args = parser.parse_args()
    if args.cmd == "init":
        st = load_state(reset=True)
        pr.render_all(st, REPORTS_DIR)
        print(json.dumps({"status": "initialized", "equity": st["equity"], "end_date_ist": st["end_date_ist"]}, indent=2))
    elif args.cmd == "run":
        st = load_state(reset=False)
        st = evaluate_and_trade(st, allow_new_entries=True)
        pr.render_all(st, REPORTS_DIR)
        print(json.dumps({"status": "ok", "day": st["day_number"], "equity": st["equity"], "open_trades": len(st["open_trades"])}, indent=2))
    else:
        st = load_state(reset=False)
        print(json.dumps(st, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
