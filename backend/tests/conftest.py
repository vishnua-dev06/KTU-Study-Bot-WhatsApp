import copy
import sys
from pathlib import Path

import pytest
from bson import ObjectId
from gridfs.errors import NoFile
from pymongo.errors import DuplicateKeyError

ROOT = Path(__file__).resolve().parents[2]
BACKEND = ROOT / "backend"
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))


def _matches(doc: dict, filt: dict) -> bool:
    for k, v in (filt or {}).items():
        val = doc.get(k)
        if isinstance(v, dict):
            if "$ne" in v and val == v["$ne"]:
                return False
            if "$nin" in v and val in v["$nin"]:
                return False
        elif val != v:
            return False
    return True


class FakeCursor:
    def __init__(self, docs: list[dict]):
        self._docs = docs

    def sort(self, key_or_list, direction=1):
        if isinstance(key_or_list, list):
            for k, d in reversed(key_or_list):
                self._docs.sort(key=lambda x: str(x.get(k, "")), reverse=(d == -1))
        else:
            self._docs.sort(
                key=lambda x: x.get(key_or_list, 0), reverse=(direction == -1)
            )
        return self

    def limit(self, n: int):
        self._docs = self._docs[:n]
        return self

    async def to_list(self, length=None):
        if length is None:
            return copy.deepcopy(self._docs)
        return copy.deepcopy(self._docs[:length])


class FakeAggCursor:
    def __init__(self, docs: list[dict]):
        self._docs = docs

    async def to_list(self, length=None):
        return copy.deepcopy(self._docs[:length] if length else self._docs)


class FakeCollection:
    def __init__(self, name: str):
        self.name = name
        self.docs: list[dict] = []
        self.indexes: list[dict] = []

    async def create_index(self, keys, **kwargs):
        self.indexes.append({"keys": keys, **kwargs})
        return "idx"

    async def find_one(self, filt: dict):
        for d in self.docs:
            if _matches(d, filt):
                return copy.deepcopy(d)
        return None

    def find(self, filt: dict | None = None):
        matched = [copy.deepcopy(d) for d in self.docs if _matches(d, filt or {})]
        return FakeCursor(matched)

    async def insert_one(self, doc: dict):
        if self.name == "processed_messages":
            for d in self.docs:
                if d.get("message_id") == doc.get("message_id"):
                    raise DuplicateKeyError("duplicate message_id")
        if self.name == "resources":
            for d in self.docs:
                if (
                    d.get("category") == doc.get("category")
                    and d.get("year") == doc.get("year")
                    and d.get("branch") == doc.get("branch")
                    and d.get("semester") == doc.get("semester")
                    and d.get("subject") == doc.get("subject")
                ):
                    if doc.get("file_sha256") and d.get("file_sha256") == doc.get("file_sha256"):
                        raise DuplicateKeyError("duplicate file")
                    if doc.get("video_url") and d.get("video_url") == doc.get("video_url"):
                        raise DuplicateKeyError("duplicate video")
        self.docs.append(copy.deepcopy(doc))
        return True

    async def update_one(self, filt: dict, update: dict, upsert: bool = False):
        for d in self.docs:
            if _matches(d, filt):
                for k, v in update.get("$set", {}).items():
                    d[k] = copy.deepcopy(v)
                return
        if upsert:
            new_doc = dict(filt)
            for k, v in update.get("$setOnInsert", {}).items():
                new_doc[k] = copy.deepcopy(v)
            for k, v in update.get("$set", {}).items():
                new_doc[k] = copy.deepcopy(v)
            self.docs.append(new_doc)

    async def update_many(self, filt: dict, update: dict):
        for d in self.docs:
            if _matches(d, filt):
                for k, v in update.get("$set", {}).items():
                    d[k] = copy.deepcopy(v)

    async def find_one_and_update(self, filt: dict, update: dict, upsert: bool = False, return_document=None):
        target = None
        for d in self.docs:
            if _matches(d, filt):
                target = d
                break
        if target is None and upsert:
            target = dict(filt)
            self.docs.append(target)
        if target is not None:
            for k, inc in update.get("$inc", {}).items():
                target[k] = target.get(k, 0) + inc
        return copy.deepcopy(target)

    async def find_one_and_delete(self, filt: dict):
        for i, d in enumerate(self.docs):
            if _matches(d, filt):
                return copy.deepcopy(self.docs.pop(i))
        return None

    async def delete_many(self, filt: dict):
        before = len(self.docs)
        self.docs = [d for d in self.docs if not _matches(d, filt)]
        deleted = before - len(self.docs)
        return type("FakeDeleteResult", (), {"deleted_count": deleted})()

    async def count_documents(self, filt: dict):
        return sum(1 for d in self.docs if _matches(d, filt))

    def aggregate(self, pipeline: list[dict]):
        rows = list(self.docs)
        for stage in pipeline:
            if "$match" in stage:
                rows = [d for d in rows if _matches(d, stage["$match"])]
            elif "$group" in stage:
                id_spec = stage["$group"]["_id"]
                groups: dict = {}
                for r in rows:
                    if isinstance(id_spec, str) and id_spec.startswith("$"):
                        key = r.get(id_spec[1:])
                    else:
                        key = tuple((k, r.get(v[1:])) for k, v in id_spec.items())
                    groups[key] = groups.get(key, 0) + 1
                new_rows = []
                for key, total in groups.items():
                    if isinstance(id_spec, dict):
                        key_val = dict(key)
                    else:
                        key_val = key
                    new_rows.append({"_id": key_val, "total": total})
                rows = new_rows
            elif "$sort" in stage:
                for k, direction in reversed(list(stage["$sort"].items())):
                    rows.sort(key=lambda x: x.get(k, 0), reverse=(direction == -1))
            elif "$limit" in stage:
                rows = rows[: stage["$limit"]]
        return FakeAggCursor(rows)


class FakeGridOut:
    def __init__(self, filename: str, data: bytes):
        self.filename = filename
        self._data = data
        self._pos = 0

    async def read(self, size: int = -1) -> bytes:
        if self._pos >= len(self._data):
            return b""
        if size is None or size < 0:
            chunk = self._data[self._pos :]
            self._pos = len(self._data)
            return chunk
        chunk = self._data[self._pos : self._pos + size]
        self._pos += len(chunk)
        return chunk


class FakeGridFSBucket:
    def __init__(self):
        self.files: dict[ObjectId, dict] = {}

    async def upload_from_stream(self, filename: str, source: bytes, metadata=None) -> ObjectId:
        oid = ObjectId()
        self.files[oid] = {
            "filename": filename,
            "data": bytes(source),
            "metadata": metadata or {},
        }
        return oid

    async def open_download_stream(self, file_id: ObjectId) -> FakeGridOut:
        entry = self.files.get(file_id)
        if not entry:
            raise NoFile(f"No GridFS file {file_id}")
        return FakeGridOut(entry["filename"], entry["data"])

    async def delete(self, file_id: ObjectId) -> None:
        if file_id not in self.files:
            raise NoFile(f"No GridFS file {file_id}")
        del self.files[file_id]


class FakeMongoDB:
    def __init__(self):
        self.platform_users = FakeCollection("platform_users")
        self.resources = FakeCollection("resources")
        self.resource_requests = FakeCollection("resource_requests")
        self.conversations = FakeCollection("conversations")
        self.processed_messages = FakeCollection("processed_messages")
        self.admin_users = FakeCollection("admin_users")
        self.audit_logs = FakeCollection("audit_logs")
        self.whatsapp_auth = FakeCollection("whatsapp_auth")
        self.resource_categories = FakeCollection("resource_categories")
        self.counters = FakeCollection("counters")
        self.gridfs = FakeGridFSBucket()

    async def command(self, name: str):
        return {"ok": 1}


@pytest.fixture
def fake_env(tmp_path, monkeypatch):
    from app import config
    from app.api import main
    from app.database import db
    from app.services import chatbot

    fake_db = FakeMongoDB()
    storage = tmp_path / "storage"
    storage.mkdir(parents=True, exist_ok=True)
    (storage / "resources").mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(db, "database", fake_db)
    monkeypatch.setattr(db, "get_db", lambda: fake_db)
    monkeypatch.setattr(db, "get_gridfs_bucket", lambda _db=None: fake_db.gridfs)
    monkeypatch.setattr(chatbot, "get_db", lambda: fake_db)
    monkeypatch.setattr(chatbot, "get_gridfs_bucket", lambda _db=None: fake_db.gridfs)
    monkeypatch.setattr(main, "get_db", lambda: fake_db)
    monkeypatch.setattr(main, "get_gridfs_bucket", lambda _db=None: fake_db.gridfs)

    async def _noop_connect():
        db.database = fake_db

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
    return fake_db, storage
