import pytest
from app.services.risk import calculate_position_risk

def test_position_sizing_and_leverage_margin():
    out = calculate_position_risk(1000, 2, 100, 98, 10, "long", 106)
    assert out["planned_price_risk"] == 20
    assert out["position_quantity"] == 10
    assert out["position_notional"] == 1000
    assert out["estimated_initial_margin"] == 100
    assert out["reward_to_risk"] == 3

def test_stop_direction_is_validated():
    with pytest.raises(ValueError):
        calculate_position_risk(1000, 2, 100, 101, 5, "long")
