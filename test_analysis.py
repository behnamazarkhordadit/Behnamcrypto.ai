from app.services.analysis import analyze_ohlcv


def _rows_up():
    rows = []
    for i in range(120):
        p = 100 + i * 0.2
        rows.append([i * 14_400_000, p, p + 1, p - 1, p + 0.2, 1000 + i])
    return rows


def test_analysis_contract_and_smc_fields():
    out = analyze_ohlcv(_rows_up(), "BTC/USDT", "binance", "4h", "spot")
    assert out["symbol"] == "BTC/USDT"
    assert out["trend"] in {"bullish", "bearish", "neutral"}
    assert out["watchlist_signal"] in {"long_watch", "short_watch", "no_trade"}
    assert "market_structure" in out
    assert "liquidity_sweeps" in out
    assert "fair_value_gaps" in out
    assert "order_blocks_heuristic" in out


def test_flat_market_rsi_is_finite():
    rows = [[i, 100, 101, 99, 100, 100] for i in range(100)]
    out = analyze_ohlcv(rows, "BTC/USDT", "binance", "1h", "spot")
    assert out["rsi14"] == 50.0



def test_smc_range_and_displacement_fields_exist():
    out = analyze_ohlcv(_rows_up(), "BTC/USDT", "binance", "4h", "spot")
    assert out["dealing_range"]["price_location"] in {"premium", "discount", "equilibrium"}
    assert "equal_high_pools" in out["liquidity_sweeps"]
    assert "latest_candle_displacement" in out["displacement"]


def _mock_tf(tf, trend, event='none', sweep_high=False, sweep_low=False, location='equilibrium'):
    return {
        'symbol': 'BTC/USDT', 'exchange': 'binance', 'market_type': 'spot',
        'timeframe': tf, 'price': 100.0, 'trend': trend, 'ema20': 99.0, 'atr14': 2.0,
        'market_structure': {
            'latest_event': event,
            'latest_swing_low': {'price': 96.0},
            'latest_swing_high': {'price': 104.0},
        },
        'liquidity_sweeps': {'sell_side_sweep_proxy': sweep_low, 'buy_side_sweep_proxy': sweep_high},
        'dealing_range': {'price_location': location},
        'fair_value_gaps': [{'type': 'bullish_fvg', 'lower': 98.0, 'upper': 99.0}],
        'order_blocks_heuristic': [],
    }


def test_multi_timeframe_prefers_aligned_long_candidate():
    from app.services.multi_timeframe import build_multi_timeframe_report
    report = build_multi_timeframe_report({
        '4h': _mock_tf('4h', 'bullish'),
        '1h': _mock_tf('1h', 'bullish'),
        '15m': _mock_tf('15m', 'bullish', event='BOS_up', sweep_low=True, location='discount'),
    })
    assert report['decision'] == 'long_scenario_preferred'
    assert report['preferred_scenario']['direction'] == 'long'
    assert report['scenarios']['long']['status'] == 'candidate'
    assert report['scenarios']['long']['stop_reference'] < report['scenarios']['long']['entry_zone']['low']


def test_multi_timeframe_blocks_long_when_higher_timeframe_is_bearish():
    from app.services.multi_timeframe import build_multi_timeframe_report
    report = build_multi_timeframe_report({
        '4h': _mock_tf('4h', 'bearish'),
        '1h': _mock_tf('1h', 'bearish'),
        '15m': _mock_tf('15m', 'bullish', event='BOS_up', sweep_low=True, location='discount'),
    })
    assert report['scenarios']['long']['status'] == 'blocked'
    assert report['preferred_scenario'] is None
    assert report['decision'] == 'no_trade_wait_for_confirmation'


def test_ema_backtest_returns_metrics_and_next_open_execution():
    from app.services.backtest import run_ema_backtest
    rows = []
    price = 100.0
    for i in range(180):
        # Smooth trend waves create multiple EMA transitions.
        import math
        price = 100 + i * 0.12 + math.sin(i / 7) * 4
        rows.append([i * 3600000, price, price * 1.01, price * .99, price, 1000])
    out = run_ema_backtest(rows, 5, 15, 1000, 0.0005, 0.0002, "both")
    assert out["sample"]["candles"] == 180
    assert out["parameters"]["execution"] == "next_candle_open"
    assert out["final_balance"] > 0
    assert "max_drawdown_pct" in out


def test_ema_backtest_rejects_bad_periods():
    from app.services.backtest import run_ema_backtest
    import pytest
    with pytest.raises(ValueError):
        run_ema_backtest([], 20, 20)
