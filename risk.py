from __future__ import annotations


def calculate_position_risk(
    equity: float,
    risk_percent: float,
    entry: float,
    stop: float,
    leverage: float = 1.0,
    direction: str = "long",
    target: float | None = None,
    fee_rate: float = 0.0005,
) -> dict:
    """Position sizing from stop distance. Leverage changes margin, not planned price risk."""
    if equity <= 0 or entry <= 0 or stop <= 0:
        raise ValueError("equity, entry and stop must be greater than zero")
    if not 0 < risk_percent <= 10:
        raise ValueError("risk_percent must be greater than 0 and at most 10")
    if not 1 <= leverage <= 125:
        raise ValueError("leverage must be between 1 and 125")
    if not 0 <= fee_rate <= 0.02:
        raise ValueError("fee_rate must be between 0 and 0.02")
    if direction not in ("long", "short"):
        raise ValueError("direction must be long or short")
    if direction == "long" and stop >= entry:
        raise ValueError("For a long position, stop must be below entry")
    if direction == "short" and stop <= entry:
        raise ValueError("For a short position, stop must be above entry")
    if target is not None:
        if target <= 0 or (direction == "long" and target <= entry) or (direction == "short" and target >= entry):
            raise ValueError("Target must be beyond entry in the trade direction")

    risk_cash = equity * risk_percent / 100
    stop_distance = abs(entry - stop)
    quantity = risk_cash / stop_distance
    notional = quantity * entry
    margin = notional / leverage
    # Approximate taker fees on entry and exit, not funding or slippage.
    estimated_round_trip_fees = notional * fee_rate * 2
    gross_risk = risk_cash
    net_risk_estimate = gross_risk + estimated_round_trip_fees
    reward = abs(target - entry) * quantity if target is not None else None
    return {
        "direction": direction,
        "equity": equity,
        "risk_percent": risk_percent,
        "planned_price_risk": risk_cash,
        "entry": entry,
        "stop": stop,
        "stop_distance": stop_distance,
        "stop_distance_percent": stop_distance / entry * 100,
        "position_quantity": quantity,
        "position_notional": notional,
        "estimated_initial_margin": margin,
        "leverage": leverage,
        "estimated_round_trip_fees": estimated_round_trip_fees,
        "estimated_loss_including_fees": net_risk_estimate,
        "target": target,
        "potential_gross_reward": reward,
        "reward_to_risk": (reward / risk_cash) if reward is not None else None,
        "warnings": [
            "این محاسبه تخمینی است و لغزش قیمت، فاندینگ، کارمزد واقعی و ریسک لیکوییدیشن را کامل پوشش نمی‌دهد.",
            "اهرم مقدار ریسک دلاری محاسبه‌شده بر اساس حدضرر را کاهش نمی‌دهد؛ فقط مارجین موردنیاز را تغییر می‌دهد.",
            "در قراردادهای خطی USDT مقدار quantity معمولاً بر حسب واحد دارایی پایه است؛ مشخصات قرارداد صرافی را بررسی کنید.",
        ],
    }
