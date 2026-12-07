from __future__ import annotations
from typing import Any
import math
import pandas as pd


def run_ema_backtest(candles: list[list[float]], fast_period: int = 20, slow_period: int = 50,
                     initial_balance: float = 1000.0, fee_rate: float = 0.0005,
                     slippage_rate: float = 0.0002, direction_mode: str = "both") -> dict[str, Any]:
    if not 2 <= fast_period < slow_period <= 200:
        raise ValueError("Periods must satisfy 2 <= fast_period < slow_period <= 200")
    if initial_balance <= 0 or fee_rate < 0 or slippage_rate < 0 or fee_rate > .02 or slippage_rate > .02:
        raise ValueError("Invalid balance, fee or slippage")
    if direction_mode not in ("both", "long_only"):
        raise ValueError("direction_mode must be both or long_only")
    if len(candles) < slow_period + 5:
        raise ValueError(f"At least {slow_period + 5} candles are required")

    df = pd.DataFrame(candles, columns=["timestamp", "open", "high", "low", "close", "volume"])
    df["fast"] = df.close.ewm(span=fast_period, adjust=False).mean()
    df["slow"] = df.close.ewm(span=slow_period, adjust=False).mean()
    df["signal"] = 0
    cross_up = (df.fast > df.slow) & (df.fast.shift(1) <= df.slow.shift(1))
    cross_down = (df.fast < df.slow) & (df.fast.shift(1) >= df.slow.shift(1))
    df.loc[cross_up, "signal"] = 1
    df.loc[cross_down, "signal"] = -1

    balance = initial_balance
    position = 0
    entry_price = 0.0
    entry_time = None
    trades: list[dict[str, Any]] = []
    equity_curve = [initial_balance]
    # Signal is known at candle close; execution is conservatively modeled at next candle open.
    for i in range(1, len(df) - 1):
        signal = int(df.iloc[i].signal)
        if signal == 0:
            equity_curve.append(balance)
            continue
        next_bar = df.iloc[i + 1]
        raw_price = float(next_bar.open)
        if not math.isfinite(raw_price) or raw_price <= 0:
            equity_curve.append(balance)
            continue
        desired = 1 if signal == 1 else (-1 if direction_mode == "both" else 0)
        if desired == position:
            equity_curve.append(balance)
            continue
        if position != 0:
            exit_price = raw_price * (1 - slippage_rate if position == 1 else 1 + slippage_rate)
            gross = position * (exit_price / entry_price - 1) * balance_at_entry
            exit_fee = abs(balance_at_entry * (exit_price / entry_price)) * fee_rate
            net = gross - entry_fee - exit_fee
            balance += net
            trades.append({"side": "long" if position == 1 else "short", "entry_time": entry_time,
                           "exit_time": int(next_bar.timestamp), "entry_price": round(entry_price, 10),
                           "exit_price": round(exit_price, 10), "net_pnl": round(net, 6),
                           "return_pct_on_allocated_capital": round(net / balance_at_entry * 100, 4) if balance_at_entry else 0,
                           "reason": "opposite_ema_cross"})
            position = 0
        if desired != 0:
            entry_price = raw_price * (1 + slippage_rate if desired == 1 else 1 - slippage_rate)
            entry_time = int(next_bar.timestamp)
            balance_at_entry = balance
            entry_fee = balance_at_entry * fee_rate
            position = desired
        equity_curve.append(balance)
    if position != 0:
        last = df.iloc[-1]
        exit_price = float(last.close) * (1 - slippage_rate if position == 1 else 1 + slippage_rate)
        gross = position * (exit_price / entry_price - 1) * balance_at_entry
        exit_fee = abs(balance_at_entry * (exit_price / entry_price)) * fee_rate
        net = gross - entry_fee - exit_fee
        balance += net
        trades.append({"side": "long" if position == 1 else "short", "entry_time": entry_time,
                       "exit_time": int(last.timestamp), "entry_price": round(entry_price, 10),
                       "exit_price": round(exit_price, 10), "net_pnl": round(net, 6),
                       "return_pct_on_allocated_capital": round(net / balance_at_entry * 100, 4) if balance_at_entry else 0,
                       "reason": "end_of_data"})
        equity_curve.append(balance)

    pnls = [t["net_pnl"] for t in trades]
    wins = [x for x in pnls if x > 0]
    losses = [x for x in pnls if x < 0]
    peak = initial_balance
    max_dd = 0.0
    for value in equity_curve:
        peak = max(peak, value)
        if peak > 0:
            max_dd = max(max_dd, (peak - value) / peak * 100)
    gross_profit = sum(wins)
    gross_loss = abs(sum(losses))
    return {
        "strategy": "EMA crossover",
        "parameters": {"fast_period": fast_period, "slow_period": slow_period,
                       "direction_mode": direction_mode, "fee_rate": fee_rate,
                       "slippage_rate": slippage_rate, "execution": "next_candle_open", "position_sizing": "100_percent_equity_per_trade", "leverage": 1},
        "sample": {"candles": len(df), "start_timestamp": int(df.iloc[0].timestamp),
                   "end_timestamp": int(df.iloc[-1].timestamp)},
        "initial_balance": round(initial_balance, 6), "final_balance": round(balance, 6),
        "net_pnl": round(balance - initial_balance, 6),
        "total_return_pct": round((balance / initial_balance - 1) * 100, 4),
        "trades_count": len(trades), "win_rate_pct": round(len(wins) / len(trades) * 100, 2) if trades else 0,
        "profit_factor": round(gross_profit / gross_loss, 4) if gross_loss else (None if not gross_profit else "infinite"),
        "max_drawdown_pct": round(max_dd, 4), "drawdown_basis": "realized_closed_trade_equity_only", "trades": trades[-100:],
        "limitations": ["Educational baseline only; not a predictive model.",
                        "Uses next-candle open execution to reduce look-ahead bias.",
                        "No funding, liquidation, exchange contract multiplier or market impact model.",
                        "No parameter optimization or out-of-sample validation; results are historical and may overfit.",
                        "Assumes full account equity allocation at 1x exposure; no leverage or intratrade mark-to-market drawdown."]
    }
