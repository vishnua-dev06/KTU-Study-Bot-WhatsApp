import asyncio

from app.database import db
from tests.conftest import FakeMongoDB


def test_ensure_indexes_and_seed(monkeypatch):
    monkeypatch.setattr(db, "ADMINS", {"919999999999"})
    fake_db = FakeMongoDB()

    asyncio.run(db.ensure_indexes_and_seed(fake_db))
    assert len(fake_db.resource_categories.docs) == 4
    assert any(
        a["phone_number"] == "919999999999" and a["is_active"] is True
        for a in fake_db.admin_users.docs
    )
    assert len(fake_db.resources.indexes) >= 4
