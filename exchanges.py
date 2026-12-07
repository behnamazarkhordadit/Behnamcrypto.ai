import time
from typing import Any
import ccxt.async_support as ccxt
from app.config import settings

SUPPORTED_EXCHANGES = ("binance", "bybit", "okx", "kucoin", "lbank")
_MARKETS_CACHE: dict[str, tuple[float, Any]] = {}
FUTURES_ADAPTERS = {"binance": "binanceusdm", "bybit": "bybit", "okx": "okx", "kucoin": "kucoinfutures"}


class ExchangeService:
    """Read-only CCXT market-data adapter. No private credentials or order methods."""

    def __init__(self) -> None:
        self.timeout = settings.request_timeout_ms

    def _client(self, exchange_id: str, market_type: str = "spot"):
        exchange_id = exchange_id.lower().strip()
        if exchange_id not in SUPPORTED_EXCHANGES:
            raise ValueError(f"Unsupported exchange. Choose one of: {', '.join(SUPPORTED_EXCHANGES)}")
        if market_type not in ("spot", "future"):
            raise ValueError("market_type must be 'spot' or 'future'")
        adapter_id = exchange_id
        if market_type == "future":
            adapter_id = FUTURES_ADAPTERS.get(exchange_id)
            if adapter_id is None:
                raise ValueError(f"Futures market data is not configured for {exchange_id}; use spot or another exchange")
        cls = getattr(ccxt, adapter_id, None)
        if cls is None:
            raise ValueError(f"Exchange adapter '{adapter_id}' is unavailable in this CCXT build")
        options = {"defaultType": "swap" if market_type == "future" else "spot"}
        return cls({"enableRateLimit": True, "timeout": self.timeout, "options": options})

    @staticmethod
    def _normalize_symbol(symbol: str) -> str:
        value = symbol.strip().upper().replace("-", "/").replace("_", "/")
        if ":" in value:
            return value
        if "/" not in value:
            for quote in ("USDT", "USDC", "USD", "BTC", "ETH", "EUR"):
                if value.endswith(quote) and len(value) > len(quote):
                    return f"{value[:-len(quote)]}/{quote}"
        return value

    async def _load_markets(self, client: Any) -> None:
        """Reuse recently loaded market metadata so each request does not re-download it."""
        key = client.id + ":" + str(client.options.get("defaultType"))
        cached = _MARKETS_CACHE.get(key)
        if cached and time.time() - cached[0] < settings.markets_cache_seconds:
            client.set_markets(cached[1])
            return
        markets = await client.load_markets()
        _MARKETS_CACHE[key] = (time.time(), markets)

    async def _resolve_symbol(self, client: Any, symbol: str, market_type: str) -> str:
        normalized = self._normalize_symbol(symbol)
        await self._load_markets(client)
        if market_type == "spot":
            if normalized in client.markets:
                return normalized
            raise ValueError(f"Spot market '{normalized}' was not found on this exchange")

        # Unified CCXT perpetual symbols usually look like BTC/USDT:USDT.
        base_quote = normalized.split(":", 1)[0]
        candidates = []
        for market_symbol, market in client.markets.items():
            if not market.get("swap"):
                continue
            if market.get("active") is False:
                continue
            if market_symbol.split(":", 1)[0] == base_quote:
                candidates.append((market_symbol, market))
        if not candidates:
            raise ValueError(f"Perpetual/swap market '{base_quote}' was not found on this exchange")
        # Prefer linear USDT/USDC contracts when the requested quote is a stablecoin.
        requested_quote = base_quote.split("/")[-1]
        candidates.sort(key=lambda item: (0 if item[1].get("linear") else 1,
                                          0 if item[1].get("settle") == requested_quote else 1))
        return candidates[0][0]

    @staticmethod
    def _ticker_payload(exchange_id: str, data: dict[str, Any], market_type: str) -> dict[str, Any]:
        return {
            "exchange": exchange_id,
            "symbol": data.get("symbol"),
            "market_type": market_type,
            "last": data.get("last"),
            "bid": data.get("bid"),
            "ask": data.get("ask"),
            "high_24h": data.get("high"),
            "low_24h": data.get("low"),
            "base_volume": data.get("baseVolume"),
            "quote_volume": data.get("quoteVolume"),
            "change_24h_pct": data.get("percentage"),
            "timestamp": data.get("timestamp"),
            "source": "exchange_public_api",
        }

    @staticmethod
    def drop_unclosed(rows: list[list[float]], tf_ms: int, now_ms: int | None = None) -> list[list[float]]:
        """Remove the still-forming last candle so signals are based on closed candles only."""
        now_ms = int(time.time() * 1000) if now_ms is None else now_ms
        if rows and rows[-1][0] + tf_ms > now_ms:
            return rows[:-1]
        return rows

    async def ticker(self, exchange_id: str, symbol: str, market_type: str = "spot") -> dict[str, Any]:
        client = self._client(exchange_id, market_type)
        try:
            resolved = await self._resolve_symbol(client, symbol, market_type)
            data = await client.fetch_ticker(resolved)
            return self._ticker_payload(exchange_id.lower(), data, market_type)
        finally:
            await client.close()

    async def ohlcv(self, exchange_id: str, symbol: str, timeframe: str, limit: int,
                    market_type: str) -> list[list[float]]:
        client = self._client(exchange_id, market_type)
        try:
            resolved = await self._resolve_symbol(client, symbol, market_type)
            rows = await client.fetch_ohlcv(resolved, timeframe=timeframe, limit=limit + 1)
            rows = self.drop_unclosed(rows, client.parse_timeframe(timeframe) * 1000)
            if not rows:
                raise ValueError(f"No OHLCV candles returned for {resolved}")
            return rows[-limit:]
        finally:
            await client.close()


exchange_service = ExchangeService()
