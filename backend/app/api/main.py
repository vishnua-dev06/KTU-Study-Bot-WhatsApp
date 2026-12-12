import base64
import hashlib
import json
import logging
import re
import secrets
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from gridfs.errors import NoFile
from pydantic import BaseModel
from pymongo.errors import DuplicateKeyError

from app.config import (
    INTERNAL_API_TOKEN,
    LOG_LEVEL,
    MAX_UPLOAD_MB,
    RATE_LIMIT_MAX_REQUESTS,
    RATE_LIMIT_WINDOW_SECONDS,
    STORAGE_BACKEND,
    STORAGE_DIR,
)
from app.database.db import close, connect, get_db, get_gridfs_bucket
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
    version="1.2.0",
    lifespan=lifespan,
)


class IncomingMessage(BaseModel):
    platform_user_id: str
    display_name: str | None = None
    text: str
    message_id: str | None = None
    admin_identity: str | None = None


class AuthFileItem(BaseModel):
    filename: str
    content_b64: str


class AuthStatePayload(BaseModel):
    files: list[AuthFileItem]


AUTH_FILENAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,160}\.json$")
MAX_AUTH_FILES = 1000
MAX_AUTH_FILE_BYTES = 1024 * 1024


def is_valid_auth_filename(filename: str) -> bool:
    if not filename or ".." in filename or "/" in filename or "\\" in filename:
        return False
    return bool(AUTH_FILENAME_RE.match(filename))


def authorize(value: str) -> None:
    expected = f"Bearer {INTERNAL_API_TOKEN}"
    if not INTERNAL_API_TOKEN or not secrets.compare_digest(value, expected):
        raise HTTPException(status_code=401, detail="Unauthorized")


@app.get("/health")
async def health():
    db_status = "unknown"
    try:
        db = get_db()
        await db.command("ping")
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

    file_sha256 = hashlib.sha256(data).hexdigest()
    mime_type = resolve_mime_type(name, file.content_type)

    if STORAGE_BACKEND == "gridfs":
        bucket = get_gridfs_bucket()
        gridfs_oid = await bucket.upload_from_stream(
            name,
            data,
            metadata={
                "subject": state["subject"],
                "category": state["category"],
                "year": state["year"],
                "branch": state["branch"],
                "semester": state["semester"],
                "sha256": file_sha256,
                "mime_type": mime_type,
            },
        )
        try:
            return await save_uploaded_file(
                platform_user_id,
                name,
                None,
                mime_type,
                len(data),
                file_sha256,
                state,
                admin_identity or None,
                gridfs_file_id=str(gridfs_oid),
            )
        except DuplicateKeyError:
            try:
                await bucket.delete(gridfs_oid)
            except Exception:
                pass
            return reply(
                f"⚠️ This exact file is already uploaded for *{state['subject'].upper()}* ({state['category']})."
            )
        except Exception as exc:
            try:
                await bucket.delete(gridfs_oid)
            except Exception:
                pass
            logger.exception("Failed to save uploaded file metadata (GridFS)")
            raise HTTPException(status_code=500, detail="Failed to persist resource") from exc

    folder = STORAGE_DIR / "resources"
    folder.mkdir(parents=True, exist_ok=True)
    safe_name = f"{uuid.uuid4().hex}{suffix}"
    target = folder / safe_name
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
    except DuplicateKeyError:
        target.unlink(missing_ok=True)
        return reply(
            f"⚠️ This exact file is already uploaded for *{state['subject'].upper()}* ({state['category']})."
        )
    except Exception as exc:
        target.unlink(missing_ok=True)
        logger.exception("Failed to save uploaded file")
        raise HTTPException(status_code=500, detail="Failed to persist resource") from exc


async def _stream_gridfs(grid_out, chunk_size: int = 65536):
    while True:
        chunk = await grid_out.read(chunk_size)
        if not chunk:
            break
        yield chunk


@app.get("/internal/files/{resource_id}")
async def download_file(
    resource_id: int, authorization: str = Header(default="")
):
    authorize(authorization)
    db = get_db()
    row = await db.resources.find_one({"id": resource_id})
    if not row:
        raise HTTPException(status_code=404, detail="Resource file not found")

    if row.get("gridfs_file_id"):
        try:
            oid = ObjectId(row["gridfs_file_id"])
            bucket = get_gridfs_bucket()
            grid_out = await bucket.open_download_stream(oid)
        except (InvalidId, NoFile) as exc:
            raise HTTPException(status_code=404, detail="GridFS file missing") from exc
        file_name = row.get("file_name") or getattr(grid_out, "filename", None) or "resource.pdf"
        safe_disp = re.sub(r'["\r\n\\]', "_", file_name)
        mime_type = resolve_mime_type(file_name, row.get("mime_type"))
        return StreamingResponse(
            _stream_gridfs(grid_out),
            media_type=mime_type,
            headers={"Content-Disposition": f'attachment; filename="{safe_disp}"'},
        )

    if not row.get("storage_path"):
        raise HTTPException(status_code=404, detail="Resource file not found")

    path = Path(row["storage_path"]).resolve()
    try:
        path.relative_to(STORAGE_DIR.resolve())
    except ValueError as exc:
        raise HTTPException(status_code=403, detail="Invalid storage path") from exc

    if not path.is_file():
        raise HTTPException(status_code=404, detail="File missing on disk")

    file_name = row.get("file_name") or path.name
    mime_type = resolve_mime_type(file_name, row.get("mime_type"))
    return FileResponse(path=path, filename=file_name, media_type=mime_type)


@app.get("/internal/auth-state")
async def get_auth_state(authorization: str = Header(default="")):
    authorize(authorization)
    db = get_db()
    rows = await db.whatsapp_auth.find({}).to_list(length=MAX_AUTH_FILES)
    files = [
        {
            "filename": r["filename"],
            "content_b64": r["content_b64"],
            "updated_at": (
                r["updated_at"].isoformat() if r.get("updated_at") else None
            ),
        }
        for r in rows
        if is_valid_auth_filename(r.get("filename", ""))
    ]
    return {"files": files}


@app.put("/internal/auth-state")
async def put_auth_state(
    payload: AuthStatePayload, authorization: str = Header(default="")
):
    authorize(authorization)
    if len(payload.files) == 0:
        raise HTTPException(status_code=400, detail="Auth snapshot cannot be empty")
    if len(payload.files) > MAX_AUTH_FILES:
        raise HTTPException(status_code=413, detail="Too many auth files")

    validated: list[tuple[str, str]] = []
    seen_names: set[str] = set()
    for item in payload.files:
        if not is_valid_auth_filename(item.filename):
            raise HTTPException(status_code=400, detail="Invalid auth filename")
        if item.filename in seen_names:
            raise HTTPException(status_code=400, detail="Duplicate auth filename")
        try:
            raw_bytes = base64.b64decode(item.content_b64, validate=True)
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Invalid base64 payload") from exc
        if len(raw_bytes) == 0 or len(raw_bytes) > MAX_AUTH_FILE_BYTES:
            raise HTTPException(status_code=400, detail="Invalid auth file size")
        try:
            json.loads(raw_bytes.decode("utf-8"))
        except Exception as exc:
            raise HTTPException(status_code=400, detail="Auth file must be valid JSON") from exc
        seen_names.add(item.filename)
        validated.append((item.filename, item.content_b64))

    if "creds.json" not in seen_names:
        raise HTTPException(status_code=400, detail="Snapshot must include creds.json")

    db = get_db()
    now = datetime.now(timezone.utc)
    for fname, content_b64 in validated:
        await db.whatsapp_auth.update_one(
            {"filename": fname},
            {
                "$set": {"content_b64": content_b64, "updated_at": now},
                "$setOnInsert": {"filename": fname},
            },
            upsert=True,
        )
    await db.whatsapp_auth.delete_many({"filename": {"$nin": list(seen_names)}})
    return {"status": "ok", "count": len(validated)}


@app.delete("/internal/auth-state")
async def delete_auth_state(authorization: str = Header(default="")):
    authorize(authorization)
    db = get_db()
    res = await db.whatsapp_auth.delete_many({})
    deleted = int(getattr(res, "deleted_count", 0))
    logger.info("Cleared whatsapp_auth collection (%d document(s))", deleted)
    return {"status": "ok", "deleted": deleted}
