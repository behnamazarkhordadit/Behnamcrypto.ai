from typing import Any
import numpy as np
import pandas as pd

VALID_TF = {"1m", "5m", "15m", "30m", "1h", "2h", "4h", "6h", "12h", "1d", "1w"}


def _structure_and_liquidity(df: pd.DataFrame) -> dict[str, Any]:
    highs, lows = df.high, df.low
    swings: list[dict[str, Any]] = []
    for i in range(2, len(df) - 2):
        if highs.iloc[i] == highs.iloc[i-2:i+3].max():
            swings.append({"type": "swing_high", "price": float(highs.iloc[i]), "index": i})
        if lows.iloc[i] == lows.iloc[i-2:i+3].min():
            swings.append({"type": "swing_low", "price": float(lows.iloc[i]), "index": i})
    swing_highs = [x for x in swings if x["type"] == "swing_high"]
    swing_lows = [x for x in swings if x["type"] == "swing_low"]
    close = float(df.close.iloc[-1])
    last_high = swing_highs[-1] if swing_highs else None
    last_low = swing_lows[-1] if swing_lows else None

    # A close beyond the latest confirmed pivot is a simple structure-break proxy.
    break_up = bool(last_high and close > last_high["price"])
    break_down = bool(last_low and close < last_low["price"])
    prior_trend = "neutral"
    if len(swing_highs) >= 2 and len(swing_lows) >= 2:
        hh = swing_highs[-1]["price"] > swing_highs[-2]["price"]
        hl = swing_lows[-1]["price"] > swing_lows[-2]["price"]
        lh = swing_highs[-1]["price"] < swing_highs[-2]["price"]
        ll = swing_lows[-1]["price"] < swing_lows[-2]["price"]
        prior_trend = "bullish" if hh and hl else "bearish" if lh and ll else "neutral"
    structure_event = "BOS_up" if break_up and prior_trend != "bearish" else \
                      "CHoCH_up" if break_up and prior_trend == "bearish" else \
                      "BOS_down" if break_down and prior_trend != "bullish" else \
                      "CHoCH_down" if break_down and prior_trend == "bullish" else "none"

    # Sweep proxy: wick runs beyond a recent pivot, then candle closes back inside.
    tail = df.tail(20)
    recent_high = max((x["price"] for x in swing_highs[-3:]), default=None)
    recent_low = min((x["price"] for x in swing_lows[-3:]), default=None)
    last = df.iloc[-1]
    sweep_high = bool(recent_high is not None and float(last.high) > recent_high and close < recent_high)
    sweep_low = bool(recent_low is not None and float(last.low) < recent_low and close > recent_low)

    # Three-candle fair-value-gap candidates; only the latest 30 bars are scanned.
    fvgs = []
    start = max(2, len(df) - 30)
    for i in range(start, len(df)):
        if float(df.low.iloc[i]) > float(df.high.iloc[i-2]):
            fvgs.append({"type": "bullish_fvg", "lower": float(df.high.iloc[i-2]),
                         "upper": float(df.low.iloc[i]), "index": i})
        if float(df.high.iloc[i]) < float(df.low.iloc[i-2]):
            fvgs.append({"type": "bearish_fvg", "lower": float(df.high.iloc[i]),
                         "upper": float(df.low.iloc[i-2]), "index": i})

    # Heuristic OB: last opposite candle among the 5 bars preceding a 1.5x ATR displacement.
    atr_series = pd.concat([df.high-df.low, (df.high-df.close.shift()).abs(),
                            (df.low-df.close.shift()).abs()], axis=1).max(axis=1).rolling(14).mean()
    order_blocks = []
    for i in range(max(5, len(df)-20), len(df)-1):
        atr = atr_series.iloc[i]
        if not pd.notna(atr) or atr <= 0:
            continue
        body = abs(float(df.close.iloc[i+1]) - float(df.open.iloc[i+1]))
        if body < 1.5 * float(atr):
            continue
        direction = "bullish" if df.close.iloc[i+1] > df.open.iloc[i+1] else "bearish"
        for j in range(i, max(i-5, -1), -1):
            opposite = (direction == "bullish" and df.close.iloc[j] < df.open.iloc[j]) or \
                       (direction == "bearish" and df.close.iloc[j] > df.open.iloc[j])
            if opposite:
                order_blocks.append({"type": f"{direction}_ob_heuristic", "lower": float(df.low.iloc[j]),
                                     "upper": float(df.high.iloc[j]), "index": j})
                break

    # Equal-high / equal-low clusters are possible liquidity pools, not resting-order data.
    tolerance = max(close * 0.0015, 1e-12)
    def pool_clusters(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        clusters: list[dict[str, Any]] = []
        for item in items[-12:]:
            match = next((c for c in clusters if abs(c["mean_price"] - item["price"]) <= tolerance), None)
            if match:
                match["prices"].append(item["price"])
                match["indices"].append(item["index"])
                match["mean_price"] = float(np.mean(match["prices"]))
            else:
                clusters.append({"mean_price": item["price"], "prices": [item["price"]], "indices": [item["index"]]})
        return [{"price": c["mean_price"], "touches": len(c["prices"]), "indices": c["indices"]}
                for c in clusters if len(c["prices"]) >= 2][-5:]

    equal_highs = pool_clusters(swing_highs)
    equal_lows = pool_clusters(swing_lows)
    range_high = float(df.high.tail(50).max())
    range_low = float(df.low.tail(50).min())
    equilibrium = (range_high + range_low) / 2
    location = "premium" if close > equilibrium else "discount" if close < equilibrium else "equilibrium"
    last_atr = float(atr_series.iloc[-1]) if pd.notna(atr_series.iloc[-1]) else None
    last_body = abs(float(last.close) - float(last.open))
    displacement = bool(last_atr and last_body >= 1.5 * last_atr)

    return {
        "recent_swings": swings[-10:],
        "market_structure": {"prior_swing_trend": prior_trend, "latest_event": structure_event,
                             "latest_swing_high": last_high, "latest_swing_low": last_low,
                             "break_confirmed_by_close": bool(break_up or break_down)},
        "liquidity_sweeps": {"buy_side_sweep_proxy": sweep_high, "sell_side_sweep_proxy": sweep_low,
                             "reference_high": recent_high, "reference_low": recent_low,
                             "equal_high_pools": equal_highs, "equal_low_pools": equal_lows},
        "dealing_range": {"high_50": range_high, "low_50": range_low, "equilibrium_50": equilibrium,
                          "price_location": location},
        "displacement": {"latest_candle_displacement": displacement, "body_size": last_body,
                         "atr_multiple": (last_body / last_atr) if last_atr else None},
        "fair_value_gaps": fvgs[-6:],
        "order_blocks_heuristic": order_blocks[-4:],
    }


def analyze_ohlcv(rows: list[list[float]], symbol: str, exchange: str, timeframe: str, market_type: str) -> dict[str, Any]:
    if len(rows) < 60:
        raise ValueError("At least 60 candles are required for a meaningful analysis")
    df = pd.DataFrame(rows, columns=["time", "open", "high", "low", "close", "volume"])
    close, high, low = df.close, df.high, df.low
    df["ema20"] = close.ewm(span=20, adjust=False).mean()
    df["ema50"] = close.ewm(span=50, adjust=False).mean()
    delta = close.diff()
    gain = delta.clip(lower=0).ewm(alpha=1/14, adjust=False).mean()
    loss = (-delta.clip(upper=0)).ewm(alpha=1/14, adjust=False).mean()
    rs = gain / loss.replace(0, np.nan)
    rsi_series = 100 - (100 / (1 + rs))
    rsi_series = rsi_series.mask((loss == 0) & (gain > 0), 100.0)
    rsi_series = rsi_series.mask((gain == 0) & (loss > 0), 0.0)
    rsi_series = rsi_series.mask((gain == 0) & (loss == 0), 50.0)
    df["rsi14"] = rsi_series
    tr = pd.concat([high-low, (high-close.shift()).abs(), (low-close.shift()).abs()], axis=1).max(axis=1)
    df["atr14"] = tr.rolling(14).mean()
    last = df.iloc[-1]
    recent = df.tail(50)
    support, resistance, price = float(recent.low.min()), float(recent.high.max()), float(last.close)
    trend = "bullish" if last.ema20 > last.ema50 and price > last.ema20 else \
            "bearish" if last.ema20 < last.ema50 and price < last.ema20 else "neutral"
    rsi = float(last.rsi14) if pd.notna(last.rsi14) else None
    atr = float(last.atr14) if pd.notna(last.atr14) else None
    structure = _structure_and_liquidity(df)
    observations = []
    if trend == "bullish": observations.append("EMA20 بالاتر از EMA50 و قیمت بالای EMA20 است")
    elif trend == "bearish": observations.append("EMA20 پایین‌تر از EMA50 و قیمت زیر EMA20 است")
    if rsi is not None and rsi >= 70: observations.append("RSI در محدوده اشباع خرید است")
    elif rsi is not None and rsi <= 30: observations.append("RSI در محدوده اشباع فروش است")
    if structure["market_structure"]["latest_event"] != "none":
        observations.append(f"رویداد ساختار قیمت: {structure['market_structure']['latest_event']}")
    if structure["liquidity_sweeps"]["buy_side_sweep_proxy"]: observations.append("احتمال جمع‌آوری نقدینگی بالای سقف اخیر؛ نیازمند تأیید")
    if structure["liquidity_sweeps"]["sell_side_sweep_proxy"]: observations.append("احتمال جمع‌آوری نقدینگی زیر کف اخیر؛ نیازمند تأیید")

    decision = "no_trade"
    if trend == "bullish" and rsi is not None and 35 < rsi < 68: decision = "long_watch"
    elif trend == "bearish" and rsi is not None and 32 < rsi < 65: decision = "short_watch"
    stop = (price - 1.5*atr) if decision == "long_watch" and atr else \
           (price + 1.5*atr) if decision == "short_watch" and atr else None
    direction = 1 if decision == "long_watch" else -1 if decision == "short_watch" else 0
    targets = [price + direction*atr*x for x in (1.5, 2.5, 3.5)] if atr and direction else []
    return {
        "symbol": symbol.upper(), "exchange": exchange, "market_type": market_type, "timeframe": timeframe,
        "as_of_ms": int(last.time), "price": price, "trend": trend, "rsi14": rsi,
        "ema20": float(last.ema20), "ema50": float(last.ema50), "atr14": atr,
        "support_50_candles": support, "resistance_50_candles": resistance,
        **structure, "watchlist_signal": decision, "proposed_stop_reference": stop,
        "target_references": targets, "observations": observations,
        "limitations": [
            "این خروجی غربالگری الگوریتمی است، نه توصیه مالی یا سیگنال قطعی.",
            "BOS/CHoCH و Sweep با قواعد ساده OHLCV تخمین زده می‌شوند و جریان سفارش واقعی را نشان نمی‌دهند.",
            "FVG و Order Block شناسایی‌شده تقریبی و مبتنی بر قواعد کندلی هستند؛ اعتبارسنجی چندتایم‌فریمی و حجم لازم است.",
            "Equal High/Low و Premium/Discount از محدوده ۵۰ کندل تخمین زده می‌شوند و داده دفتر سفارش نیستند.",
            "حمایت و مقاومت، کمینه و بیشینه ۵۰ کندل اخیر هستند.",
            "برای معاملات فیوچرز، نماد قرارداد و نوع تسویه وابسته به صرافی است.",
        ],
        "data_source": "public_exchange_ohlcv",
    }
