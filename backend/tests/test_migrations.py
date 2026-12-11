import asyncio

from app.database import db


class _MockTx:
    async def __aenter__(self):
        return self

    async def __aexit__(self, exc_type, exc, tb):
        return False


class _MockMigrationConn:
    def __init__(self):
        self.calls: list[str] = []

    def transaction(self):
        return _MockTx()

    async def execute(self, sql: str, *args):
        self.calls.append(" ".join(sql.split()))
        return "OK"

    async def fetch(self, sql: str, *args):
        self.calls.append(" ".join(sql.split()))
        return []


def test_run_migrations_uses_advisory_lock(monkeypatch):
    monkeypatch.setattr(db, "ADMINS", {"919999999999"})
    conn = _MockMigrationConn()

    executed = asyncio.run(db.run_migrations(conn))
    assert "001_initial_schema.sql" in executed
    assert any("pg_advisory_lock" in c for c in conn.calls)
    assert any("pg_advisory_unlock" in c for c in conn.calls)
    assert conn.calls[-1].startswith("SELECT pg_advisory_unlock")
