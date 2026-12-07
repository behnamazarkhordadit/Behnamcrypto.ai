from fastapi import FastAPI, HTTPException, Query, Depends, Header, Request
import hmac, time
from collections import defaultdict, deque
import asyncio
from pydantic import BaseModel, Field
from fastapi.middleware.cors import CORSMiddleware
from app.config import settings
from app.services.exchanges import exchange_service, SUPPORTED_EXCHANGES
from app.services.analysis import analyze_ohlcv, VALID_TF
from app.services.risk import calculate_position_risk
from app.services.multi_timeframe import build_multi_timeframe_report
from app.services.derivatives import fetch_derivatives_metrics
from app.services.backtest import run_ema_backtest
from app.services.journal import create_trade, list_trades, delete_trade, backup_db, export_trades

_RATE_BUCKETS: dict[str, deque] = defaultdict(deque)


def require_api_key(x_api_key: str = Header(default="")) -> None:
    """Journal protection: key required if configured; mandatory when ENVIRONMENT=production."""
    if not settings.api_key:
        if settings.environment.lower() == "production":
            raise HTTPException(status_code=503, detail="Journal disabled: set API_KEY when ENVIRONMENT=production")
        return
    if not hmac.compare_digest(x_api_key, settings.api_key):
        raise HTTPException(status_code=401, detail="Invalid or missing X-API-Key")


def journal_guard(request: Request, x_api_key: str = Header(default="")) -> None:
    """API-key check plus a simple per-client sliding-window rate limit (in-memory, single process)."""
    require_api_key(x_api_key)
    limit = settings.journal_rate_limit_per_min
    if limit <= 0:
        return
    client = request.client.host if request.client else "unknown"
    now = time.monotonic()
    bucket = _RATE_BUCKETS[client]
    while bucket and now - bucket[0] > 60:
        bucket.popleft()
    if len(bucket) >= limit:
        raise HTTPException(status_code=429, detail="Too many requests; try again in a minute")
    bucket.append(now)


app = FastAPI(title=settings.app_name, version="0.6.1",
              description="Public market data, rule-based analysis, backtesting and manual trade journal API; no exchange order placement")
class BacktestRequest(BaseModel):
    exchange: str = "binance"
    symbol: str = "BTC/USDT"
    timeframe: str = "1h"
    market_type: str = "future"
    limit: int = Field(default=1000, ge=100, le=1000)
    fast_period: int = Field(default=20, ge=2, le=100)
    slow_period: int = Field(default=50, ge=3, le=200)
    initial_balance: float = Field(default=1000, gt=0, le=10000000)
    fee_rate: float = Field(default=0.0005, ge=0, le=0.02)
    slippage_rate: float = Field(default=0.0002, ge=0, le=0.02)
    direction_mode: str = "both"


class JournalTradeRequest(BaseModel):
    exchange: str = "manual"
    symbol: str = Field(min_length=3, max_length=30)
    market_type: str = "future"
    direction: str
    entry: float = Field(gt=0)
    exit: float = Field(gt=0)
    quantity: float = Field(gt=0)
    fees: float = Field(default=0, ge=0)
    notes: str = Field(default="", max_length=2000)


class RiskRequest(BaseModel):
    equity: float = Field(gt=0)
    risk_percent: float = Field(gt=0, le=10)
    entry: float = Field(gt=0)
    stop: float = Field(gt=0)
    leverage: float = Field(default=1, ge=1, le=125)
    direction: str = "long"
    target: float | None = Field(default=None, gt=0)
    fee_rate: float = Field(default=0.0005, ge=0, le=0.02)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.allowed_origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)


def _validate_exchange(exchange: str) -> None:
    if exchange.lower() not in SUPPORTED_EXCHANGES:
        raise HTTPException(status_code=400, detail=f"Unsupported exchange. Supported: {', '.join(SUPPORTED_EXCHANGES)}")


def _validate_market_type(market_type: str) -> None:
    if market_type not in ("spot", "future"):
        raise HTTPException(status_code=400, detail="market_type must be spot or future")


@app.get("/health")
async def health():
    return {"status": "ok", "service": settings.app_name, "api_version": "0.6.1",
            "mode": "public_data_and_manual_journal_no_exchange_orders", "supported_exchanges": SUPPORTED_EXCHANGES,
            "capabilities": ["ticker", "ohlcv", "ema", "rsi", "atr", "market_structure_proxy", "fvg_proxy", "order_block_heuristic", "risk_calculator", "multi_timeframe_confluence", "derivatives_metrics_best_effort", "ema_backtest", "sqlite_trade_journal"]}


@app.get("/v1/exchanges")
async def exchanges():
    return {"items": [{"id": x, "name": x.title(), "public_market_data": True,
                       "private_trading": False, "spot": True,
                       "futures": x in ("binance", "bybit", "okx", "kucoin")}
                      for x in SUPPORTED_EXCHANGES]}


@app.get("/v1/ticker")
async def ticker(exchange: str = "binance", symbol: str = "BTC/USDT", market_type: str = "spot"):
    _validate_exchange(exchange)
    _validate_market_type(market_type)
    try:
        return await exchange_service.ticker(exchange, symbol, market_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Market data provider error: {str(e)}")


@app.get("/v1/ohlcv")
async def ohlcv(exchange: str = "binance", symbol: str = "BTC/USDT", timeframe: str = "4h",
                limit: int = Query(200, ge=60, le=1000), market_type: str = "spot"):
    _validate_exchange(exchange)
    _validate_market_type(market_type)
    if timeframe not in VALID_TF:
        raise HTTPException(status_code=400, detail="Unsupported timeframe")
    try:
        rows = await exchange_service.ohlcv(exchange, symbol, timeframe, limit, market_type)
        return {"exchange": exchange, "symbol": symbol.upper(), "timeframe": timeframe,
                "market_type": market_type, "candles": rows}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"OHLCV provider error: {str(e)}")


@app.get("/v1/analyze")
async def analyze(exchange: str = "binance", symbol: str = "BTC/USDT", timeframe: str = "4h",
                  limit: int = Query(200, ge=60, le=1000), market_type: str = "spot"):
    _validate_exchange(exchange)
    _validate_market_type(market_type)
    if timeframe not in VALID_TF:
        raise HTTPException(status_code=400, detail="Unsupported timeframe")
    try:
        rows = await exchange_service.ohlcv(exchange, symbol, timeframe, limit, market_type)
        return analyze_ohlcv(rows, symbol, exchange, timeframe, market_type)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Analysis provider error: {str(e)}")


@app.get("/v1/analyze/multi")
async def analyze_multi_timeframe(exchange: str = "binance", symbol: str = "BTC/USDT",
                                 market_type: str = "spot", limit: int = Query(240, ge=60, le=1000)):
    """Fetch 4h/1h/15m candles and produce a rule-based confluence report."""
    _validate_exchange(exchange)
    _validate_market_type(market_type)
    try:
        timeframes = ("4h", "1h", "15m")
        rows_by_tf = await asyncio.gather(*[
            exchange_service.ohlcv(exchange, symbol, tf, limit, market_type) for tf in timeframes
        ])
        analyses = {tf: analyze_ohlcv(rows, symbol, exchange, tf, market_type)
                    for tf, rows in zip(timeframes, rows_by_tf)}
        return build_multi_timeframe_report(analyses)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Multi-timeframe analysis provider error: {str(e)}")


@app.post("/v1/risk/calculate")
async def risk_calculate(payload: RiskRequest):
    try:
        return calculate_position_risk(**payload.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/v1/derivatives/metrics")
async def derivatives_metrics(exchange: str = "binance", symbol: str = "BTC/USDT"):
    _validate_exchange(exchange)
    try:
        return await fetch_derivatives_metrics(exchange, symbol)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Derivatives data provider error: {str(e)}")


@app.post("/v1/backtest/ema")
async def backtest_ema(payload: BacktestRequest):
    _validate_exchange(payload.exchange)
    _validate_market_type(payload.market_type)
    if payload.timeframe not in VALID_TF:
        raise HTTPException(status_code=400, detail="Unsupported timeframe")
    if payload.fast_period >= payload.slow_period:
        raise HTTPException(status_code=400, detail="fast_period must be smaller than slow_period")
    try:
        candles = await exchange_service.ohlcv(payload.exchange, payload.symbol, payload.timeframe,
                                               payload.limit, payload.market_type)
        result = run_ema_backtest(candles, payload.fast_period, payload.slow_period,
                                  payload.initial_balance, payload.fee_rate,
                                  payload.slippage_rate, payload.direction_mode)
        result.update({"exchange": payload.exchange, "symbol": payload.symbol.upper(),
                       "timeframe": payload.timeframe, "market_type": payload.market_type})
        return result
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=502, detail=f"Backtest data provider error: {str(e)}")


@app.post("/v1/journal/trades", dependencies=[Depends(journal_guard)])
async def journal_add_trade(payload: JournalTradeRequest):
    try:
        if payload.market_type not in ("spot", "future"):
            raise ValueError("market_type must be spot or future")
        return create_trade(payload.model_dump())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.get("/v1/journal/trades", dependencies=[Depends(journal_guard)])
async def journal_get_trades(limit: int = Query(100, ge=1, le=500)):
    return list_trades(limit)


@app.delete("/v1/journal/trades/{trade_id}", dependencies=[Depends(journal_guard)])
async def journal_remove_trade(trade_id: int):
    if not delete_trade(trade_id):
        raise HTTPException(status_code=404, detail="Trade not found")
    return {"deleted": True, "id": trade_id}


@app.post("/v1/journal/backup", dependencies=[Depends(journal_guard)])
async def journal_backup():
    return backup_db()


@app.get("/v1/journal/export", dependencies=[Depends(journal_guard)])
async def journal_export():
    return {"items": export_trades()}
