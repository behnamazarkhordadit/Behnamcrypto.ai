# Change log

## 0.6.1
- CI: patch AndroidManifest after `flutter create` to add INTERNET permission (release APKs had none); cleartext HTTP enabled only when the API URL is http://; removed push trigger that built an emulator-only APK; JDK 17 step.
- Backend: optional `API_KEY` protects journal endpoints (Flutter sends `X-API-Key` from `--dart-define=API_KEY`); DELETE added to CORS methods.
- Backend: markets metadata cached (default 600s) to cut repeated `load_markets()` calls; unclosed last candle dropped from OHLCV so analysis/backtest use closed candles only.
- Backtest: exit fee computed on exit notional.
- Docker: persistent volume for SQLite journal, non-root user, port bound to 127.0.0.1.
- Flutter: negative numbers formatted correctly; tickers load in parallel with per-symbol errors; exchange selectable in Tools; deprecated `withOpacity` removed.
- Journal hardening: `ENVIRONMENT=production` forces `API_KEY`; per-IP rate limit; WAL mode; daily automatic backup with pruning; `POST /v1/journal/backup` and `GET /v1/journal/export`; configurable `DATA_DIR`; Docker healthcheck and optional `.env`; `Caddyfile.example` and `scripts/backup_journal.sh`.
- Flutter: delete button (with confirmation) for journal entries.
- Removed `__pycache__`/`.pytest_cache`, added `.gitignore`.

## 0.6.0
- Added best-effort public derivatives metrics endpoint for open interest, funding rate and recent liquidations, with per-metric unsupported/error reporting.
- Added EMA crossover historical backtest endpoint. Signals are evaluated at candle close and simulated at the next candle open; fees and configurable slippage are included.
- Added persistent SQLite manual-trade journal with trade PnL, list/summary and delete endpoints.
- Added Flutter Tools section for derivatives metrics, EMA backtesting and manual trade journal entry/history.
- No exchange credentials or order placement were added.

## 0.5.0
- Multi-timeframe 4h/1h/15m analysis and risk calculator.
