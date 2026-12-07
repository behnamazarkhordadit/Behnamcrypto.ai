import pytest
from fastapi import HTTPException
from app.services import journal


def _trade(**kw):
    base = {"exchange": "manual", "symbol": "BTC/USDT", "market_type": "future",
            "direction": "long", "entry": 100, "exit": 105, "quantity": 2, "fees": 1, "notes": ""}
    base.update(kw)
    return base


def test_backup_creates_consistent_copy_and_prunes(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "DB_PATH", tmp_path / "journal.db")
    journal.create_trade(_trade())
    for _ in range(3):
        journal.backup_db(keep=2)
    files = sorted((tmp_path / "backups").glob("trading_journal_*.db"))
    assert 1 <= len(files) <= 2
    import sqlite3
    conn = sqlite3.connect(files[-1])
    try:
        assert conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0] == 1
    finally:
        conn.close()


def test_export_returns_all_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "DB_PATH", tmp_path / "journal.db")
    journal.create_trade(_trade())
    journal.create_trade(_trade(direction="short", exit=95))
    assert len(journal.export_trades()) == 2


def test_production_requires_api_key(monkeypatch):
    from app import main
    monkeypatch.setattr(main.settings, "api_key", "")
    monkeypatch.setattr(main.settings, "environment", "production")
    with pytest.raises(HTTPException) as e:
        main.require_api_key("")
    assert e.value.status_code == 503
    monkeypatch.setattr(main.settings, "environment", "development")
    main.require_api_key("")  # open in development


def test_rate_limit_blocks_after_limit(monkeypatch):
    from app import main

    class C:
        host = "1.2.3.4"

    class R:
        client = C()

    main._RATE_BUCKETS.clear()
    monkeypatch.setattr(main.settings, "api_key", "")
    monkeypatch.setattr(main.settings, "environment", "development")
    monkeypatch.setattr(main.settings, "journal_rate_limit_per_min", 3)
    for _ in range(3):
        main.journal_guard(R(), "")
    with pytest.raises(HTTPException) as e:
        main.journal_guard(R(), "")
    assert e.value.status_code == 429
