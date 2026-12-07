from __future__ import annotations
import sqlite3
from pathlib import Path
from datetime import datetime, timezone
from typing import Any
from app.config import settings

DATA_DIR = Path(settings.data_dir) if settings.data_dir else Path(__file__).resolve().parents[2] / "data"
DB_PATH = DATA_DIR / "trading_journal.db"


def _connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("""CREATE TABLE IF NOT EXISTS trades (
        id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
        exchange TEXT NOT NULL, symbol TEXT NOT NULL, market_type TEXT NOT NULL,
        direction TEXT NOT NULL, entry REAL NOT NULL, exit REAL NOT NULL,
        quantity REAL NOT NULL, fees REAL NOT NULL DEFAULT 0,
        notes TEXT NOT NULL DEFAULT '', pnl REAL NOT NULL
    )""")
    conn.commit()
    return conn


def create_trade(data: dict[str, Any]) -> dict[str, Any]:
    row = _create_trade(data)
    maybe_daily_backup()
    return row


def _create_trade(data: dict[str, Any]) -> dict[str, Any]:
    direction = data["direction"].lower()
    if direction not in ("long", "short"):
        raise ValueError("direction must be long or short")
    entry, exit_price, qty, fees = (float(data[k]) for k in ("entry", "exit", "quantity", "fees"))
    if min(entry, exit_price, qty) <= 0 or fees < 0:
        raise ValueError("Prices and quantity must be positive; fees cannot be negative")
    gross = (exit_price - entry) * qty * (1 if direction == "long" else -1)
    pnl = gross - fees
    created = datetime.now(timezone.utc).isoformat()
    conn = _connect()
    try:
        cur = conn.execute("INSERT INTO trades(created_at,exchange,symbol,market_type,direction,entry,exit,quantity,fees,notes,pnl) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                           (created, data["exchange"], data["symbol"].upper(), data["market_type"], direction,
                            entry, exit_price, qty, fees, data.get("notes", ""), pnl))
        conn.commit()
        row = dict(conn.execute("SELECT * FROM trades WHERE id=?", (cur.lastrowid,)).fetchone())
        return row
    finally:
        conn.close()


def list_trades(limit: int = 100) -> dict[str, Any]:
    conn = _connect()
    try:
        rows = [dict(x) for x in conn.execute("SELECT * FROM trades ORDER BY id DESC LIMIT ?", (limit,)).fetchall()]
        all_rows = conn.execute("SELECT COUNT(*) n, COALESCE(SUM(pnl),0) pnl, COALESCE(SUM(CASE WHEN pnl>0 THEN 1 ELSE 0 END),0) wins FROM trades").fetchone()
        n = int(all_rows["n"])
        return {"items": rows, "summary": {"trades_count": n, "net_pnl": round(float(all_rows["pnl"]), 6),
                "win_rate_pct": round(int(all_rows["wins"]) / n * 100, 2) if n else 0}}
    finally:
        conn.close()


def delete_trade(trade_id: int) -> bool:
    conn = _connect()
    try:
        cur = conn.execute("DELETE FROM trades WHERE id=?", (trade_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def backup_db(keep: int | None = None) -> dict[str, Any]:
    """Consistent online copy of the journal into <db folder>/backups, keeping only the newest N."""
    keep = settings.journal_backups_to_keep if keep is None else keep
    conn = _connect()
    try:
        folder = DB_PATH.parent / "backups"
        folder.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        target = folder / f"trading_journal_{stamp}.db"
        dest = sqlite3.connect(target)
        try:
            conn.backup(dest)
        finally:
            dest.close()
        old = sorted(folder.glob("trading_journal_*.db"))[:-keep] if keep > 0 else []
        for f in old:
            f.unlink(missing_ok=True)
        return {"file": target.name, "kept": len(list(folder.glob("trading_journal_*.db")))}
    finally:
        conn.close()


def maybe_daily_backup() -> None:
    """Best-effort: create at most one backup per UTC day; never breaks a trade write."""
    try:
        folder = DB_PATH.parent / "backups"
        today = datetime.now(timezone.utc).strftime("%Y%m%d")
        if not list(folder.glob(f"trading_journal_{today}_*.db")):
            backup_db()
    except Exception:
        pass


def export_trades() -> list[dict[str, Any]]:
    conn = _connect()
    try:
        return [dict(x) for x in conn.execute("SELECT * FROM trades ORDER BY id").fetchall()]
    finally:
        conn.close()
