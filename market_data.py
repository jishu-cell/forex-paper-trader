#!/usr/bin/env python3
"""
Standalone Live Market Data, Technicals & Option Pricer for 2-Week India Forex Paper Trader.
Pure Python standard library (zero external dependencies) — runs identically on Windows & GitHub Actions.
"""

from __future__ import annotations

import concurrent.futures
import json
import math
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

IST = timezone(timedelta(hours=5, minutes=30))
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
TV_FOREX_URL = "https://scanner.tradingview.com/forex/scan"

NSE_PAIRS: Dict[str, Dict[str, Any]] = {
    "USDINR": {
        "name": "USD/INR",
        "yahoo_ticker": "INR=X",
        "tv_symbol": "FX_IDC:USDINR",
        "nse_scale": 1.0,
        "tick_size": 0.0025,
        "lot_size": 1000,
        "margin_pct": 0.028,
        "roundtrip_fee_base": 48.0,
        "strike_step": 0.25,
    },
    "EURINR": {
        "name": "EUR/INR",
        "yahoo_ticker": "EURINR=X",
        "tv_symbol": "FX_IDC:EURINR",
        "nse_scale": 1.0,
        "tick_size": 0.0025,
        "lot_size": 1000,
        "margin_pct": 0.033,
        "roundtrip_fee_base": 50.0,
        "strike_step": 0.25,
    },
    "GBPINR": {
        "name": "GBP/INR",
        "yahoo_ticker": "GBPINR=X",
        "tv_symbol": "FX_IDC:GBPINR",
        "nse_scale": 1.0,
        "tick_size": 0.0025,
        "lot_size": 1000,
        "margin_pct": 0.038,
        "roundtrip_fee_base": 52.0,
        "strike_step": 0.25,
    },
    "JPYINR": {
        "name": "JPY/INR (100 JPY)",
        "yahoo_ticker": "JPYINR=X",
        "tv_symbol": "FX_IDC:JPYINR",
        "nse_scale": 100.0,
        "tick_size": 0.0025,
        "lot_size": 100000,
        "margin_pct": 0.038,
        "roundtrip_fee_base": 48.0,
        "strike_step": 0.25,
    },
}

MACRO_TICKERS: Dict[str, str] = {
    "DXY": "DX-Y.NYB",
    "US10Y": "^TNX",
    "BRENT": "BZ=F",
    "WTI": "CL=F",
    "VIX": "^VIX",
    "INDIAVIX": "^INDIAVIX",
    "NIFTY50": "^NSEI",
}


def now_ist() -> datetime:
    return datetime.now(timezone.utc).astimezone(IST)


def fmt_ist(dt_obj: datetime) -> str:
    return dt_obj.strftime("%Y-%m-%d %H:%M IST")


def tick_round(price: float, tick: float = 0.0025) -> float:
    return round(round(price / tick) * tick, 4)


def round_strike(price: float, step: float = 0.25) -> float:
    return round(round(price / step) * step, 2)


def is_nse_fx_open(dt_ist: datetime) -> bool:
    if dt_ist.weekday() >= 5:
        return False
    hm = dt_ist.hour * 60 + dt_ist.minute
    return 9 * 60 <= hm < 17 * 60


def fetch_yahoo_chart(ticker: str, interval: str = "1h", rng: str = "1mo", scale: float = 1.0) -> Dict[str, Any]:
    enc = urllib.parse.quote(ticker)
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{enc}?interval={interval}&range={rng}"
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    try:
        with urllib.request.urlopen(req, timeout=12) as resp:
            raw = json.loads(resp.read().decode("utf-8"))
        res = raw.get("chart", {}).get("result", [])
        if not res:
            return {"ticker": ticker, "error": "Empty chart", "candles": []}
        result = res[0]
        meta = result.get("meta", {})
        timestamps = result.get("timestamp", []) or []
        quote = (result.get("indicators", {}).get("quote") or [{}])[0]
        opens = quote.get("open", []) or []
        highs = quote.get("high", []) or []
        lows = quote.get("low", []) or []
        closes = quote.get("close", []) or []

        candles: List[Dict[str, Any]] = []
        for i, ts in enumerate(timestamps):
            o = opens[i] if i < len(opens) else None
            h = highs[i] if i < len(highs) else None
            l = lows[i] if i < len(lows) else None
            c = closes[i] if i < len(closes) else None
            if None in (o, h, l, c):
                continue
            dt_utc = datetime.fromtimestamp(ts, tz=timezone.utc)
            dt_ist = dt_utc.astimezone(IST)
            candles.append(
                {
                    "ts": int(ts),
                    "time_ist": dt_ist.strftime("%Y-%m-%d %H:%M"),
                    "open": float(o) * scale,
                    "high": float(h) * scale,
                    "low": float(l) * scale,
                    "close": float(c) * scale,
                }
            )

        reg = meta.get("regularMarketPrice")
        prev = meta.get("chartPreviousClose") or meta.get("previousClose")
        price = float(reg) * scale if reg is not None else (candles[-1]["close"] if candles else None)
        prev_val = float(prev) * scale if prev is not None else None
        day_chg = round(((price - prev_val) / prev_val) * 100.0, 3) if (price and prev_val) else None
        return {
            "ticker": ticker,
            "price": round(price, 4) if price is not None else None,
            "day_chg_pct": day_chg,
            "candles": candles,
        }
    except Exception as exc:
        return {"ticker": ticker, "error": str(exc), "candles": []}


def fetch_live_fx_prices() -> Dict[str, float]:
    """Fast live price snapshot using TradingView Forex Scanner (NSE-scaled)."""
    tv_syms = [v["tv_symbol"] for v in NSE_PAIRS.values()]
    payload = json.dumps({"symbols": {"tickers": tv_syms}, "columns": ["name", "close"]}).encode("utf-8")
    req = urllib.request.Request(
        TV_FOREX_URL,
        data=payload,
        headers={"User-Agent": UA, "Content-Type": "application/json"},
    )
    out: Dict[str, float] = {}
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        sym_to_pair = {v["tv_symbol"]: k for k, v in NSE_PAIRS.items()}
        for row in data.get("data", []):
            sym = row.get("s")
            vals = row.get("d", [])
            if sym in sym_to_pair and len(vals) >= 2 and vals[1] is not None:
                p = sym_to_pair[sym]
                val = float(vals[1])
                if NSE_PAIRS[p]["nse_scale"] == 100.0 and val < 5.0:
                    val *= 100.0
                out[p] = tick_round(val, NSE_PAIRS[p]["tick_size"])
    except Exception:
        pass

    # Fallback to Yahoo if any pair is missing
    missing = [p for p in NSE_PAIRS if p not in out]
    if missing:
        with concurrent.futures.ThreadPoolExecutor(max_workers=len(missing)) as pool:
            futs = {
                p: pool.submit(fetch_yahoo_chart, NSE_PAIRS[p]["yahoo_ticker"], "15m", "1d", NSE_PAIRS[p]["nse_scale"])
                for p in missing
            }
            for p, f in futs.items():
                d = f.result()
                if d.get("price"):
                    out[p] = tick_round(float(d["price"]), NSE_PAIRS[p]["tick_size"])
    return out


def fetch_macro_snapshot() -> Dict[str, Any]:
    res: Dict[str, Any] = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=7) as pool:
        futs = {k: pool.submit(fetch_yahoo_chart, t, "1d", "5d", 1.0) for k, t in MACRO_TICKERS.items()}
        for k, f in futs.items():
            d = f.result()
            candles = d.get("candles", [])
            chg = d.get("day_chg_pct")
            if len(candles) >= 2 and candles[-2]["close"]:
                calc_chg = round(((candles[-1]["close"] - candles[-2]["close"]) / candles[-2]["close"]) * 100.0, 3)
                if chg is None or abs(chg) < 1e-6:
                    chg = calc_chg
            res[k] = {"price": d.get("price"), "day_chg_pct": chg}

    dxy_chg = res.get("DXY", {}).get("day_chg_pct") or 0.0
    brent_chg = res.get("BRENT", {}).get("day_chg_pct") or 0.0
    wti_chg = res.get("WTI", {}).get("day_chg_pct") or 0.0
    vix_chg = res.get("VIX", {}).get("day_chg_pct") or 0.0
    ivix_chg = res.get("INDIAVIX", {}).get("day_chg_pct") or 0.0

    reasons: List[str] = []
    if abs(dxy_chg) >= 0.45:
        reasons.append(f"DXY {dxy_chg:+.2f}%")
    if max(abs(brent_chg), abs(wti_chg)) >= 2.5:
        reasons.append(f"Crude {brent_chg:+.2f}%")
    if abs(vix_chg) >= 7.0 or abs(ivix_chg) >= 8.0:
        reasons.append(f"VIX {vix_chg:+.2f}%")

    return {
        "indicators": res,
        "shock_mode": len(reasons) > 0,
        "shock_reasons": reasons,
    }


def calc_ema(values: List[float], period: int) -> Optional[float]:
    if len(values) < period:
        return None
    k = 2.0 / (period + 1)
    ema = sum(values[:period]) / period
    for v in values[period:]:
        ema = v * k + ema * (1.0 - k)
    return ema


def calc_ema_series(values: List[float], period: int) -> List[float]:
    if len(values) < period:
        return []
    k = 2.0 / (period + 1)
    ema = sum(values[:period]) / period
    out = [ema]
    for v in values[period:]:
        ema = v * k + ema * (1.0 - k)
        out.append(ema)
    return out


def calc_wilder_rsi(closes: List[float], period: int = 14) -> Optional[float]:
    if len(closes) < period + 1:
        return None
    gains = [max(closes[i] - closes[i - 1], 0.0) for i in range(1, period + 1)]
    losses = [max(closes[i - 1] - closes[i], 0.0) for i in range(1, period + 1)]
    ag, al = sum(gains) / period, sum(losses) / period
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        ag = (ag * (period - 1) + max(d, 0.0)) / period
        al = (al * (period - 1) + max(-d, 0.0)) / period
    if al == 0:
        return 100.0
    return 100.0 - (100.0 / (1.0 + ag / al))


def calc_atr(candles: List[Dict[str, Any]], period: int = 14) -> Optional[float]:
    if len(candles) < period + 1:
        return None
    trs = [
        max(
            candles[i]["high"] - candles[i]["low"],
            abs(candles[i]["high"] - candles[i - 1]["close"]),
            abs(candles[i]["low"] - candles[i - 1]["close"]),
        )
        for i in range(1, len(candles))
    ]
    atr = sum(trs[:period]) / period
    for tr in trs[period:]:
        atr = (atr * (period - 1) + tr) / period
    return atr


def calc_macd_hist(closes: List[float]) -> Optional[float]:
    if len(closes) < 35:
        return None
    e12 = calc_ema_series(closes, 12)
    e26 = calc_ema_series(closes, 26)
    off = len(e12) - len(e26)
    macd_line = [e12[i + off] - e26[i] for i in range(len(e26))]
    if len(macd_line) < 9:
        return None
    sig = calc_ema_series(macd_line, 9)
    return macd_line[-1] - sig[-1]


def calc_bb_width_pct(closes: List[float], period: int = 20) -> Optional[float]:
    if len(closes) < period:
        return None
    w = closes[-period:]
    m = sum(w) / period
    if m == 0:
        return None
    std = math.sqrt(sum((x - m) ** 2 for x in w) / period)
    return round(((4.0 * std) / m) * 100.0, 3)


def _norm_cdf(x: float) -> float:
    return 0.5 * (1.0 + math.erf(x / math.sqrt(2.0)))


def bs_fx_option_price(spot: float, strike: float, days_to_expiry: float, vol_annual: float, opt_type: str) -> float:
    """Garman-Kohlhagen FX Option pricing model (r_dom ~ 6.5%, r_for ~ 4.25% approx)."""
    t = max(days_to_expiry, 0.25) / 365.0
    r_d = 0.065
    r_f = 0.0425
    vol = max(vol_annual, 0.03)
    if spot <= 0 or strike <= 0:
        return 0.0
    d1 = (math.log(spot / strike) + (r_d - r_f + 0.5 * vol * vol) * t) / (vol * math.sqrt(t))
    d2 = d1 - vol * math.sqrt(t)
    if opt_type.upper() == "CE":
        px = spot * math.exp(-r_f * t) * _norm_cdf(d1) - strike * math.exp(-r_d * t) * _norm_cdf(d2)
    else:
        px = strike * math.exp(-r_d * t) * _norm_cdf(-d2) - spot * math.exp(-r_f * t) * _norm_cdf(-d1)
    return max(tick_round(px, 0.0025), 0.0025)


def price_option_spread(legs: List[Dict[str, Any]], spot: float, eval_dt: datetime, india_vix: Optional[float]) -> float:
    """Computes current mark-to-market unit value (per 1,000 unit lot) of a multi-leg NSE currency spread."""
    iv = max(0.045, min(0.14, ((india_vix or 15.0) / 100.0) * 0.42))
    total = 0.0
    for leg in legs:
        exp_ts = leg["expiry_ts"]
        days_left = max(0.05, (exp_ts - eval_dt.timestamp()) / 86400.0)
        px = bs_fx_option_price(spot, leg["strike"], days_left, iv, leg["type"])
        total += px if leg["side"] == "BUY" else -px
    return round(total, 4)
