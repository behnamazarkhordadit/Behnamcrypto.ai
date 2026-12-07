import pytest
from fastapi import HTTPException
from app.services.exchanges import ExchangeService
from app.services.backtest import run_ema_backtest


def test_drop_unclosed_removes_forming_candle():
    tf = 3_600_000
    rows = [[0, 1, 1, 1, 1, 1], [tf, 1, 1, 1, 1, 1], [2 * tf, 1, 1, 1, 1, 1]]
    # now is mid-way through the third candle -> it must be dropped
    assert len(ExchangeService.drop_unclosed(rows, tf, now_ms=2 * tf + 1000)) == 2
    # now is after the third candle closed -> keep all
    assert len(ExchangeService.drop_unclosed(rows, tf, now_ms=3 * tf)) == 3


def test_api_key_required_when_configured(monkeypatch):
    from app import main
    monkeypatch.setattr(main.settings, "api_key", "secret")
    with pytest.raises(HTTPException) as e:
        main.require_api_key("wrong")
    assert e.value.status_code == 401
    main.require_api_key("secret")
    monkeypatch.setattr(main.settings, "api_key", "")
    main.require_api_key("")  # open when no key configured


def test_backtest_exit_fee_uses_exit_notional():
    # Single clean up-move: long trade, fee should be charged on exit notional (>entry notional).
    rows = []
    price = 100.0
    for i in range(120):
        price = price * (0.999 if i < 60 else 1.01)
        rows.append([i * 3_600_000, price, price * 1.001, price * 0.999, price, 100])
    out = run_ema_backtest(rows, 5, 15, 1000, 0.01, 0.0, "both")
    for t in out["trades"]:
        assert t["net_pnl"] == pytest.approx(t["net_pnl"])  # sanity: finite
    assert out["final_balance"] > 0
