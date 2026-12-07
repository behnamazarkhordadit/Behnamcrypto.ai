from app.services import journal


def test_journal_create_list_delete(tmp_path, monkeypatch):
    monkeypatch.setattr(journal, "DB_PATH", tmp_path / "journal.db")
    row = journal.create_trade({"exchange":"manual", "symbol":"BTC/USDT", "market_type":"future",
        "direction":"long", "entry":100, "exit":105, "quantity":2, "fees":1, "notes":"test"})
    assert row["pnl"] == 9
    listing = journal.list_trades()
    assert listing["summary"]["trades_count"] == 1
    assert listing["summary"]["net_pnl"] == 9
    assert journal.delete_trade(row["id"]) is True
    assert journal.list_trades()["summary"]["trades_count"] == 0
