from __future__ import annotations

from typing import Any


def _latest_zone(analysis: dict[str, Any], direction: str) -> dict[str, float] | None:
    """Choose the closest directional FVG/heuristic OB around the current price."""
    price = float(analysis["price"])
    wanted = "bullish" if direction == "long" else "bearish"
    candidates: list[dict[str, float]] = []
    for item in analysis.get("fair_value_gaps", []):
        if item.get("type", "").startswith(wanted):
            candidates.append({"lower": float(item["lower"]), "upper": float(item["upper"]), "source": "FVG"})
    for item in analysis.get("order_blocks_heuristic", []):
        if item.get("type", "").startswith(wanted):
            candidates.append({"lower": float(item["lower"]), "upper": float(item["upper"]), "source": "OB_heuristic"})
    if not candidates:
        return None
    # Prefer zones on the expected pullback side; otherwise use the closest zone.
    if direction == "long":
        below = [z for z in candidates if (z["lower"] + z["upper"]) / 2 <= price]
        pool = below or candidates
    else:
        above = [z for z in candidates if (z["lower"] + z["upper"]) / 2 >= price]
        pool = above or candidates
    chosen = min(pool, key=lambda z: abs(price - (z["lower"] + z["upper"]) / 2))
    return chosen


def _scenario(direction: str, a4: dict[str, Any], a1: dict[str, Any], a15: dict[str, Any]) -> dict[str, Any]:
    h4_trend, h1_trend, m15_trend = a4["trend"], a1["trend"], a15["trend"]
    event = a15["market_structure"]["latest_event"]
    sweeps = a15["liquidity_sweeps"]
    location = a15["dealing_range"]["price_location"]

    if direction == "long":
        bias_ok = h4_trend == "bullish"
        confirm_ok = h1_trend in ("bullish", "neutral")
        trigger_ok = event in ("BOS_up", "CHoCH_up") or sweeps["sell_side_sweep_proxy"] or (m15_trend == "bullish" and a15["price"] > a15["ema20"])
        location_ok = location == "discount"
        score = sum([bias_ok, h1_trend == "bullish", event in ("BOS_up", "CHoCH_up"), bool(sweeps["sell_side_sweep_proxy"]), location_ok, m15_trend == "bullish"])
        invalidation = "زیر ناحیه ورود یا کف سوئینگ ۱۵ دقیقه"
        blocked = []
        if not bias_ok: blocked.append("روند ۴ ساعته صعودی نیست")
        if not confirm_ok: blocked.append("تأیید ۱ ساعته با سناریوی لانگ همسو نیست")
        if not trigger_ok: blocked.append("تریگر صعودی ۱۵ دقیقه‌ای مشاهده نشد")
    else:
        bias_ok = h4_trend == "bearish"
        confirm_ok = h1_trend in ("bearish", "neutral")
        trigger_ok = event in ("BOS_down", "CHoCH_down") or sweeps["buy_side_sweep_proxy"] or (m15_trend == "bearish" and a15["price"] < a15["ema20"])
        location_ok = location == "premium"
        score = sum([bias_ok, h1_trend == "bearish", event in ("BOS_down", "CHoCH_down"), bool(sweeps["buy_side_sweep_proxy"]), location_ok, m15_trend == "bearish"])
        invalidation = "بالای ناحیه ورود یا سقف سوئینگ ۱۵ دقیقه"
        blocked = []
        if not bias_ok: blocked.append("روند ۴ ساعته نزولی نیست")
        if not confirm_ok: blocked.append("تأیید ۱ ساعته با سناریوی شورت همسو نیست")
        if not trigger_ok: blocked.append("تریگر نزولی ۱۵ دقیقه‌ای مشاهده نشد")

    eligible = bias_ok and confirm_ok and trigger_ok
    zone = _latest_zone(a15, direction)
    price = float(a15["price"])
    atr = float(a15["atr14"] or 0)
    if zone:
        entry_low, entry_high = sorted([zone["lower"], zone["upper"]])
        zone_source = zone["source"]
    elif atr > 0:
        pad = 0.25 * atr
        entry_low, entry_high = (price - pad, price) if direction == "long" else (price, price + pad)
        zone_source = "ATR_fallback_not_a_SMC_zone"
    else:
        entry_low = entry_high = price
        zone_source = "current_price_fallback"

    if direction == "long":
        swing_low = a15["market_structure"].get("latest_swing_low") or {}
        stop = min(entry_low, float(swing_low.get("price", entry_low))) - (0.25 * atr)
        risk_per_unit = max(entry_high - stop, 0)
        targets = [entry_high + risk_per_unit * r for r in (2, 3)] if risk_per_unit else []
    else:
        swing_high = a15["market_structure"].get("latest_swing_high") or {}
        stop = max(entry_high, float(swing_high.get("price", entry_high))) + (0.25 * atr)
        risk_per_unit = max(stop - entry_low, 0)
        targets = [entry_low - risk_per_unit * r for r in (2, 3)] if risk_per_unit else []

    return {
        "direction": direction,
        "status": "candidate" if eligible else "blocked",
        "confluence_score": score,
        "max_score": 6,
        "entry_zone": {"low": entry_low, "high": entry_high, "source": zone_source},
        "stop_reference": stop if eligible else None,
        "target_references_2r_3r": targets if eligible else [],
        "invalidation_reference": invalidation,
        "conditions": {
            "h4_bias_aligned": bias_ok,
            "h1_confirmation_aligned": confirm_ok,
            "m15_trigger_present": trigger_ok,
            "m15_discount_for_long_or_premium_for_short": location_ok,
        },
        "blocking_reasons": blocked,
    }


def build_multi_timeframe_report(analyses: dict[str, dict[str, Any]]) -> dict[str, Any]:
    a4, a1, a15 = analyses["4h"], analyses["1h"], analyses["15m"]
    long = _scenario("long", a4, a1, a15)
    short = _scenario("short", a4, a1, a15)
    viable = [x for x in (long, short) if x["status"] == "candidate"]
    preferred = max(viable, key=lambda x: x["confluence_score"]) if viable else None
    if len(viable) == 2 and long["confluence_score"] == short["confluence_score"]:
        preferred = None
        decision = "no_trade_conflicting_or_equal_scenarios"
    elif preferred:
        decision = f"{preferred['direction']}_scenario_preferred"
    else:
        decision = "no_trade_wait_for_confirmation"
    return {
        "symbol": a15["symbol"], "exchange": a15["exchange"], "market_type": a15["market_type"],
        "price": a15["price"], "timeframes": analyses,
        "alignment": {"4h_bias": a4["trend"], "1h_confirmation": a1["trend"],
                      "15m_trigger_trend": a15["trend"], "15m_structure_event": a15["market_structure"]["latest_event"]},
        "scenarios": {"long": long, "short": short},
        "preferred_scenario": preferred,
        "decision": decision,
        "method": "rule_based_multi_timeframe_confluence",
        "limitations": [
            "این گزارش غربالگری الگوریتمی است و احتمال موفقیت یا سود را پیش‌بینی نمی‌کند.",
            "محدوده ورود از FVG/OB تخمینی ۱۵ دقیقه یا در نبود آن از ATR ساخته می‌شود؛ سفارش یا سیگنال قطعی نیست.",
            "حد ضرر و اهداف مراجع محاسباتی‌اند؛ کارمزد، اسلیپیج، Funding، نقدشوندگی و قوانین قرارداد لحاظ نشده‌اند.",
            "برای تأیید نهایی، بسته‌شدن کندل، حجم، ساختار نمودار و شرایط لحظه‌ای صرافی را بررسی کنید.",
        ],
    }
