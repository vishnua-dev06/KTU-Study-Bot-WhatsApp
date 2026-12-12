import logging
from urllib.parse import urlparse

from gridfs.asynchronous import AsyncGridFSBucket
from pymongo import ASCENDING, DESCENDING, AsyncMongoClient, ReturnDocument

from app.config import ADMINS, DATABASE_URL, MONGODB_DB_NAME

logger = logging.getLogger(__name__)

client: AsyncMongoClient | None = None
database = None


def _resolve_db_name(uri: str) -> str:
    parsed = urlparse(uri)
    path_name = (parsed.path or "").lstrip("/").split("/")[0]
    return path_name or MONGODB_DB_NAME


async def ensure_indexes_and_seed(db) -> None:
    """Create MongoDB indexes and seed categories/admins idempotently."""
    await db.platform_users.create_index([("platform_user_id", ASCENDING)], unique=True)
    await db.resources.create_index([("id", ASCENDING)], unique=True)
    await db.resources.create_index(
        [
            ("category", ASCENDING),
            ("year", ASCENDING),
            ("branch", ASCENDING),
            ("semester", ASCENDING),
            ("subject", ASCENDING),
        ]
    )
    await db.resources.create_index(
        [
            ("category", ASCENDING),
            ("year", ASCENDING),
            ("branch", ASCENDING),
            ("semester", ASCENDING),
            ("subject", ASCENDING),
            ("file_sha256", ASCENDING),
        ],
        unique=True,
        partialFilterExpression={"file_sha256": {"$type": "string"}},
    )
    await db.resources.create_index(
        [
            ("category", ASCENDING),
            ("year", ASCENDING),
            ("branch", ASCENDING),
            ("semester", ASCENDING),
            ("subject", ASCENDING),
            ("video_url", ASCENDING),
        ],
        unique=True,
        partialFilterExpression={"video_url": {"$type": "string"}},
    )
    await db.resource_requests.create_index(
        [("subject", ASCENDING), ("status", ASCENDING)]
    )
    await db.conversations.create_index([("platform_user_id", ASCENDING)], unique=True)
    await db.processed_messages.create_index([("message_id", ASCENDING)], unique=True)
    await db.processed_messages.create_index([("created_at", ASCENDING)])
    await db.admin_users.create_index([("phone_number", ASCENDING)], unique=True)
    await db.audit_logs.create_index([("created_at", DESCENDING)])
    await db.whatsapp_auth.create_index([("filename", ASCENDING)], unique=True)

    for code, display_name in (
        ("notes", "Notes"),
        ("pyq", "Previous Year Questions"),
        ("model", "Model Papers"),
        ("video", "Videos"),
    ):
        await db.resource_categories.update_one(
            {"code": code},
            {"$setOnInsert": {"code": code, "display_name": display_name}},
            upsert=True,
        )

    for admin_phone in ADMINS:
        await db.admin_users.update_one(
            {"phone_number": admin_phone},
            {
                "$set": {"is_active": True},
                "$setOnInsert": {"phone_number": admin_phone, "added_by": "env"},
            },
            upsert=True,
        )


async def next_sequence(db, name: str) -> int:
    doc = await db.counters.find_one_and_update(
        {"_id": name},
        {"$inc": {"seq": 1}},
        upsert=True,
        return_document=ReturnDocument.AFTER,
    )
    return int(doc["seq"])


async def connect():
    global client, database
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is missing")
    client = AsyncMongoClient(
        DATABASE_URL,
        serverSelectionTimeoutMS=15000,
        connectTimeoutMS=15000,
    )
    db_name = _resolve_db_name(DATABASE_URL)
    database = client[db_name]
    await database.command("ping")
    await ensure_indexes_and_seed(database)
    logger.info("Connected to MongoDB database: %s", db_name)


async def close():
    global client, database
    if client is not None:
        await client.close()
        client = None
        database = None


def get_db():
    if database is None:
        raise RuntimeError("Database is not initialized")
    return database


def get_gridfs_bucket(db=None) -> AsyncGridFSBucket:
    return AsyncGridFSBucket(db or get_db())
