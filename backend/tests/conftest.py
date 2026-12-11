import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import asyncpg
import pytest

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


class FakeState:
    def __init__(self):
        self.platform_users: dict[str, dict] = {}
        self.conversations: dict[str, dict] = {}
        self.resources: list[dict] = []
        self.next_resource_id = 1
        self.resource_requests: list[dict] = []
        self.next_request_id = 1
        self.processed_messages: dict[str, dict] = {}
        self.admin_users: dict[str, dict] = {}
        self.audit_logs: list[dict] = []


class FakeConn:
    def __init__(self, db: FakeState):
        self.db = db

    async def execute(self, query: str, *args):
        q = " ".join(query.split()).lower()
        if q.startswith("insert into platform_users"):
            jid, name = args[0], args[1]
            existing = self.db.platform_users.get(jid)
            if existing:
                if name is not None:
                    existing["display_name"] = name
                existing["last_seen_at"] = datetime.now(timezone.utc)
            else:
                self.db.platform_users[jid] = {
                    "platform_user_id": jid,
                    "display_name": name,
                    "last_seen_at": datetime.now(timezone.utc),
                }
            return "INSERT 0 1"

        if q.startswith("insert into conversations"):
            jid, state_json = args[0], args[1]
            self.db.conversations[jid] = {
                "state": json.loads(state_json),
                "updated_at": datetime.now(timezone.utc),
            }
            return "INSERT 0 1"

        if q.startswith("insert into resource_requests"):
            jid, cat, year, branch, sem, subj = args
            self.db.resource_requests.append(
                {
                    "id": self.db.next_request_id,
                    "platform_user_id": jid,
                    "category": cat,
                    "year": year,
                    "branch": branch,
                    "semester": sem,
                    "subject": subj,
                    "status": "open",
                    "created_at": datetime.now(timezone.utc),
                }
            )
            self.db.next_request_id += 1
            return "INSERT 0 1"

        if q.startswith("update resource_requests set status = 'fulfilled'"):
            cat, year, branch, sem, subj = args
            for req in self.db.resource_requests:
                if (
                    req["category"] == cat
                    and req["year"] == year
                    and req["branch"] == branch
                    and req["semester"] == sem
                    and req["subject"] == subj
                    and req["status"] == "open"
                ):
                    req["status"] = "fulfilled"
            return "UPDATE"

        if q.startswith("insert into resources"):
            if "video_url" in q:
                cat, year, branch, sem, subj, url, actor = args
                for r in self.db.resources:
                    if (
                        r["category"] == cat
                        and r["year"] == year
                        and r["branch"] == branch
                        and r["semester"] == sem
                        and r["subject"] == subj
                        and r["video_url"] == url
                    ):
                        raise asyncpg.UniqueViolationError("duplicate video")
                self.db.resources.append(
                    {
                        "id": self.db.next_resource_id,
                        "category": cat,
                        "year": year,
                        "branch": branch,
                        "semester": sem,
                        "subject": subj,
                        "storage_path": None,
                        "file_name": "Video link",
                        "mime_type": None,
                        "file_size": None,
                        "file_sha256": None,
                        "video_url": url,
                        "uploaded_by": actor,
                    }
                )
            else:
                cat, year, branch, sem, subj, path, fname, mime, size, sha, actor = args
                for r in self.db.resources:
                    if (
                        r["category"] == cat
                        and r["year"] == year
                        and r["branch"] == branch
                        and r["semester"] == sem
                        and r["subject"] == subj
                        and r["file_sha256"] == sha
                    ):
                        raise asyncpg.UniqueViolationError("duplicate file")
                self.db.resources.append(
                    {
                        "id": self.db.next_resource_id,
                        "category": cat,
                        "year": year,
                        "branch": branch,
                        "semester": sem,
                        "subject": subj,
                        "storage_path": path,
                        "file_name": fname,
                        "mime_type": mime,
                        "file_size": size,
                        "file_sha256": sha,
                        "video_url": None,
                        "uploaded_by": actor,
                    }
                )
            self.db.next_resource_id += 1
            return "INSERT 0 1"

        if q.startswith("insert into admin_users"):
            phone, actor = args
            self.db.admin_users[phone] = {
                "phone_number": phone,
                "added_by": actor,
                "is_active": True,
            }
            return "INSERT 0 1"

        if q.startswith("update admin_users set is_active = false"):
            phone = args[0]
            if phone in self.db.admin_users:
                self.db.admin_users[phone]["is_active"] = False
            return "UPDATE 1"

        if q.startswith("insert into audit_logs"):
            actor, action, ttype, tid, details = args
            self.db.audit_logs.append(
                {
                    "actor_id": actor,
                    "action": action,
                    "target_type": ttype,
                    "target_id": tid,
                    "details": json.loads(details),
                }
            )
            return "INSERT 0 1"

        return "OK"

    async def fetchrow(self, query: str, *args):
        q = " ".join(query.split()).lower()
        if q.startswith("insert into processed_messages"):
            mid, jid = args
            if mid in self.db.processed_messages:
                return None
            self.db.processed_messages[mid] = {"message_id": mid, "platform_user_id": jid}
            return {"message_id": mid}

        if "from conversations where platform_user_id" in q:
            return self.db.conversations.get(args[0])

        if q.startswith("delete from resources where id ="):
            rid = args[0]
            for i, r in enumerate(self.db.resources):
                if r["id"] == rid:
                    removed = self.db.resources.pop(i)
                    return {"id": removed["id"], "storage_path": removed["storage_path"]}
            return None

        if "from resources where id =" in q:
            rid = args[0]
            for r in self.db.resources:
                if r["id"] == rid:
                    return r
            return None

        return None

    async def fetch(self, query: str, *args):
        q = " ".join(query.split()).lower()
        if "from resources where category =" in q and not q.startswith("delete"):
            cat, year, branch, sem, subj = args
            return [
                r
                for r in self.db.resources
                if (
                    r["category"] == cat
                    and r["year"] == year
                    and r["branch"] == branch
                    and r["semester"] == sem
                    and r["subject"] == subj
                )
            ]

        if q.startswith("delete from resources where category ="):
            cat, year, branch, sem, subj = args
            kept = []
            removed = []
            for r in self.db.resources:
                if (
                    r["category"] == cat
                    and r["year"] == year
                    and r["branch"] == branch
                    and r["semester"] == sem
                    and r["subject"] == subj
                ):
                    removed.append({"id": r["id"], "storage_path": r["storage_path"]})
                else:
                    kept.append(r)
            self.db.resources = kept
            return removed

        if "from resources" in q:
            if args:
                return [r for r in self.db.resources if r["branch"] == args[0]]
            return list(self.db.resources)

        if "from admin_users where is_active = true" in q:
            return [v for v in self.db.admin_users.values() if v["is_active"]]

        if "from platform_users where platform_user_id <>" in q:
            exclude = args[0]
            return [
                {"platform_user_id": k}
                for k in self.db.platform_users
                if k != exclude
            ]

        if "from resource_requests" in q and "group by subject, category" in q:
            counts: dict[tuple, int] = {}
            for req in self.db.resource_requests:
                if req["status"] == "open":
                    k = (
                        req["subject"],
                        req["category"],
                        req["year"],
                        req["branch"],
                        req["semester"],
                    )
                    counts[k] = counts.get(k, 0) + 1
            return [
                {
                    "subject": k[0],
                    "category": k[1],
                    "year": k[2],
                    "branch": k[3],
                    "semester": k[4],
                    "total": v,
                }
                for k, v in sorted(counts.items(), key=lambda x: -x[1])
            ]

        if "from resource_requests" in q and "group by subject" in q:
            counts_s: dict[str, int] = {}
            for req in self.db.resource_requests:
                counts_s[req["subject"]] = counts_s.get(req["subject"], 0) + 1
            return [
                {"subject": k, "total": v}
                for k, v in sorted(counts_s.items(), key=lambda x: -x[1])
            ]

        return []

    async def fetchval(self, query: str, *args):
        q = " ".join(query.split()).lower()
        if q == "select 1":
            return 1
        if "from admin_users where phone_number" in q:
            row = self.db.admin_users.get(args[0])
            return bool(row and row["is_active"])
        if "count(*) from platform_users" in q:
            if args:
                return sum(1 for k in self.db.platform_users if k != args[0])
            return len(self.db.platform_users)
        if "count(*) from resources" in q:
            return len(self.db.resources)
        if "count(*) from resource_requests" in q:
            return sum(1 for r in self.db.resource_requests if r["status"] == "open")
        if "count(*) from processed_messages" in q:
            return len(self.db.processed_messages)
        return 0


class _AcquireCtx:
    def __init__(self, db: FakeState):
        self.db = db

    async def __aenter__(self):
        return FakeConn(self.db)

    async def __aexit__(self, exc_type, exc, tb):
        return False


class FakePool:
    def __init__(self):
        self.db = FakeState()

    def acquire(self):
        return _AcquireCtx(self.db)

    async def close(self):
        return None


@pytest.fixture
def fake_env(tmp_path, monkeypatch):
    from app import config
    from app.api import main
    from app.database import db
    from app.services import chatbot

    fake_pool = FakePool()
    storage = tmp_path / "storage"
    storage.mkdir(parents=True, exist_ok=True)
    (storage / "resources").mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(db, "pool", fake_pool)
    monkeypatch.setattr(db, "get_pool", lambda: fake_pool)
    monkeypatch.setattr(chatbot, "get_pool", lambda: fake_pool)
    monkeypatch.setattr(main, "get_pool", lambda: fake_pool)

    async def _noop_connect():
        db.pool = fake_pool

    async def _noop_close():
        pass

    monkeypatch.setattr(main, "connect", _noop_connect)
    monkeypatch.setattr(main, "close", _noop_close)

    monkeypatch.setattr(config, "INTERNAL_API_TOKEN", "test-secret-token")
    monkeypatch.setattr(main, "INTERNAL_API_TOKEN", "test-secret-token")
    monkeypatch.setattr(config, "ADMINS", {"919999999999"})
    monkeypatch.setattr(chatbot, "ADMINS", {"919999999999"})
    monkeypatch.setattr(config, "STORAGE_DIR", storage)
    monkeypatch.setattr(main, "STORAGE_DIR", storage)
    monkeypatch.setattr(chatbot, "STORAGE_DIR", storage)

    main.rate_limiter.reset()
    return fake_pool, storage
