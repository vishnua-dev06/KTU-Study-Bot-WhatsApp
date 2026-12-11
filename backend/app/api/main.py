import hashlib
import logging
import secrets
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import asyncpg
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from app.config import (
    INTERNAL_API_TOKEN,
    LOG_LEVEL,
    MAX_UPLOAD_MB,
    RATE_LIMIT_MAX_REQUESTS,
    RATE_LIMIT_WINDOW_SECONDS,
    STORAGE_DIR,
)
from app.database.db import close, connect, get_pool
from app.services.chatbot import (
    EXTENSION_MIME_MAP,
    process_message,
    reply,
    resolve_mime_type,
    save_uploaded_file,
    verify_upload_pending,
)
from app.services.rate_limiter import SlidingWindowRateLimiter

logging.basicConfig(
    level=getattr(logging, LOG_LEVEL, logging.INFO),
    format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
)
logger = logging.getLogger("ktu.api")

rate_limiter = SlidingWindowRateLimiter(
    max_requests=RATE_LIMIT_MAX_REQUESTS,
    window_seconds=RATE_LIMIT_WINDOW_SECONDS,
)


@asynccontextmanager
async def lifespan(_: FastAPI):
    await connect()
    STORAGE_DIR.mkdir(parents=True, exist_ok=True)
    (STORAGE_DIR / "resources").mkdir(parents=True, exist_ok=True)
    logger.info("Backend initialized; storage at %s", STORAGE_DIR)
    try:
        yield
    finally:
        await close()
        logger.info("Backend shutdown complete")


app = FastAPI(
    title="KTU Study Bot WhatsApp Backend",
    version="1.1.0",
    lifespan=lifespan,
)


class IncomingMessage(BaseModel):
    platform_user_id: str
    display_name: str | None = None
    text: str
    message_id: str | None = None
    admin_identity: str | None = None


def authorize(value: str) -> None:
    expected = f"Bearer {INTERNAL_API_TOKEN}"
    if not INTERNAL_API_TOKEN or not secrets.compare_digest(value, expected):
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.get("/health")
async def health():
    db_status = "unknown"
    try:
        pool = get_pool()
        async with pool.acquire() as conn:
            await conn.fetchval("SELECT 1")
        db_status = "connected"
    except Exception:
        db_status = "unavailable"
    return {
        "status": "ok" if db_status == "connected" else "degraded",
        "database": db_status,
        "service": "ktu-study-bot-whatsapp-backend",
    }


@app.post("/internal/message")
async def message(
    payload: IncomingMessage, authorization: str = Header(default="")
):
    authorize(authorization)
    if not rate_limiter.allow(payload.platform_user_id):
        logger.warning("Rate limit exceeded for %s", payload.platform_user_id)
        return reply(
            "⏳ You are sending messages too quickly. Please wait a moment and try again."
        )
    return await process_message(
        payload.platform_user_id,
        payload.display_name,
        payload.text,
        payload.admin_identity,
        payload.message_id,
    )


@app.post("/internal/upload")
async def upload(
    platform_user_id: str = Form(...),
    admin_identity: str = Form(default=""),
    file: UploadFile = File(...),
    authorization: str = Header(default=""),
):
    authorize(authorization)
    try:
        state = await verify_upload_pending(
            platform_user_id, admin_identity or None
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    name = Path(file.filename or "document").name
    suffix = Path(name).suffix.lower()
    if suffix not in EXTENSION_MIME_MAP:
        raise HTTPException(status_code=400, detail="Unsupported document type")

    max_bytes = MAX_UPLOAD_MB * 1024 * 1024
    data = await file.read(max_bytes + 1)
    if len(data) > max_bytes:
        raise HTTPException(status_code=413, detail="File too large")
    if len(data) == 0:
        raise HTTPException(status_code=400, detail="Empty file")

    folder = STORAGE_DIR / "resources"
    folder.mkdir(parents=True, exist_ok=True)
    safe_name = f"{uuid.uuid4().hex}{suffix}"
    target = folder / safe_name
    file_sha256 = hashlib.sha256(data).hexdigest()
    mime_type = resolve_mime_type(name, file.content_type)
    target.write_bytes(data)

    try:
        return await save_uploaded_file(
            platform_user_id,
            name,
            str(target),
            mime_type,
            len(data),
            file_sha256,
            state,
            admin_identity or None,
        )
    except asyncpg.UniqueViolationError:
        target.unlink(missing_ok=True)
        return reply(
            f"⚠️ This exact file is already uploaded for *{state['subject'].upper()}* ({state['category']})."
        )
    except Exception as exc:
        target.unlink(missing_ok=True)
        logger.exception("Failed to save uploaded file")
        raise HTTPException(status_code=500, detail="Failed to persist resource") from exc


@app.get("/internal/files/{resource_id}")
async def download_file(
    resource_id: int, authorization: str = Header(default="")
):
    authorize(authorization)
    p = get_pool()
    async with p.acquire() as c:
        row = await c.fetchrow(
            "SELECT storage_path, file_name, mime_type FROM resources WHERE id = $1",
            resource_id,
        )
    if not row or not row["storage_path"]:
        raise HTTPException(status_code=404, detail="Resource file not found")

    path = Path(row["storage_path"]).resolve()
    try:
        path.relative_to(STORAGE_DIR.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Invalid storage path") from exc

    if not path.is_file():
        raise HTTPException(status_code=404, detail="File missing on disk")

    file_name = row["file_name"] or path.name
    mime_type = resolve_mime_type(file_name, row["mime_type"])
    return FileResponse(path=path, filename=file_name, media_type=mime_type)
