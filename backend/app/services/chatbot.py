import logging
import mimetypes
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from bson import ObjectId
from gridfs.errors import NoFile
from pymongo.errors import DuplicateKeyError

from app.config import ADMINS, SESSION_TTL_HOURS, STORAGE_DIR
from app.core.catalog import (
    BRANCHES,
    SCHEMES,
    match_subject_in_list,
    parse_subject,
    search_subject,
    subject_rows,
)
from app.database.db import get_db, get_gridfs_bucket, next_sequence

logger = logging.getLogger(__name__)

EXTENSION_MIME_MAP = {
    ".pdf": "application/pdf",
    ".doc": "application/msword",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".ppt": "application/vnd.ms-powerpoint",
    ".pptx": "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    ".zip": "application/zip",
}

BRANCH_ALIASES = {
    "1": "cse",
    "cse": "cse",
    "cs": "cse",
    "computer science": "cse",
    "2": "ece",
    "ece": "ece",
    "ec": "ece",
    "electronics": "ece",
    "electronics and communication": "ece",
    "3": "eee",
    "eee": "eee",
    "ee": "eee",
    "electrical": "eee",
    "electrical and electronics": "eee",
    "4": "ice",
    "ice": "ice",
    "ic": "ice",
    "instrumentation": "ice",
    "5": "me",
    "me": "me",
    "mech": "me",
    "mechanical": "me",
    "6": "civil",
    "civil": "civil",
    "ce": "civil",
}

CATEGORY_ALIASES = {
    "1": "notes",
    "note": "notes",
    "notes": "notes",
    "2": "pyq",
    "pyq": "pyq",
    "pyqs": "pyq",
    "previous year": "pyq",
    "previous year questions": "pyq",
    "3": "model",
    "model": "model",
    "model paper": "model",
    "model papers": "model",
    "4": "video",
    "video": "video",
    "videos": "video",
}

WELCOME = (
    "🎓 *KTU Study Bot*\n\n"
    "Your KTU B.Tech study companion for notes, PYQs, model papers, and video resources.\n\n"
    "Reply with a number:\n"
    "1️⃣ Get Notes / PYQs\n"
    "2️⃣ Search Subject\n"
    "3️⃣ Request a Resource\n"
    "4️⃣ Trending Requests\n"
    "5️⃣ Help\n\n"
    "Shortcuts: type a subject name/code directly, `search network theory`, or `notes network theory`. "
    "Type *menu* anytime to return here."
)

HELP = (
    "❓ *How to use KTU Study Bot*\n\n"
    "1. Send *Hi* or *menu* to open the main menu.\n"
    "2. Choose *1* to browse by Scheme → Semester → Branch → Subject.\n"
    "3. Choose Notes, PYQ, Model Papers, or Videos.\n\n"
    "Quick shortcuts:\n"
    "• `search network theory` — search any subject\n"
    "• `notes pcect205` / `pyq signals` — jump straight to a category\n"
    "• `trending` — top requested subjects\n"
    "• `back` or `0` — previous step\n"
    "• `menu` or `home` — main menu\n\n"
    "If a file is missing, choose *5. Request this resource* after selecting the subject."
)

ADMIN_HELP = (
    "🛠 *Admin Commands*\n"
    "`!stats` — user, resource, and request counts\n"
    "`!list [branch]` — list uploaded resources\n"
    "`!requests` — view open missing-resource requests\n"
    "`!upload <category> <year> <branch> <sem> <subject>` — upload file or video URL\n"
    "`!delete <category> <year> <branch> <sem> <subject>` — delete matching resources\n"
    "`!delete id <resource_id>` — delete a specific resource by ID\n"
    "`!broadcast <message>` — send announcement to all users (with confirmation)\n"
    "`!addadmin <phone>` / `!removeadmin <phone>` — manage admins"
)


def normalize_phone(identity: str) -> str:
    return "".join(ch for ch in (identity or "").split("@")[0] if ch.isdigit())


def resolve_mime_type(file_name: str | None, stored_mime: str | None = None) -> str:
    if stored_mime and stored_mime != "application/octet-stream":
        return stored_mime
    if file_name:
        ext = Path(file_name).suffix.lower()
        if ext in EXTENSION_MIME_MAP:
            return EXTENSION_MIME_MAP[ext]
        guessed, _ = mimetypes.guess_type(file_name)
        if guessed:
            return guessed
    return "application/pdf"


MAX_POLL_OPTIONS = 12


def reply(*texts: str, notifications: list[dict] | None = None) -> dict:
    payload: dict = {
        "messages": [{"type": "text", "text": t} for t in texts if t]
    }
    if notifications:
        payload["notifications"] = notifications
    return payload


def poll_reply(
    title: str,
    options: list[dict],
    fallback_text: str,
    notifications: list[dict] | None = None,
) -> dict:
    """Build single-select poll message(s), chunked at 12 options max."""
    if not options:
        return reply(fallback_text, notifications=notifications)

    chunks = [
        options[i : i + MAX_POLL_OPTIONS]
        for i in range(0, len(options), MAX_POLL_OPTIONS)
    ]
    total = len(chunks)
    messages: list[dict] = []
    for idx, chunk in enumerate(chunks, 1):
        chunk_title = f"{title} (Part {idx}/{total})" if total > 1 else title
        messages.append(
            {
                "type": "poll",
                "title": chunk_title,
                "options": chunk,
                "fallback_text": fallback_text if idx == 1 else "",
            }
        )
    payload: dict = {"messages": messages}
    if notifications:
        payload["notifications"] = notifications
    return payload


def _welcome_response() -> dict:
    return poll_reply(
        "🎓 KTU Study Bot — Main Menu",
        [
            {"label": "1️⃣ Get Notes / PYQs", "value": "1"},
            {"label": "2️⃣ Search Subject", "value": "2"},
            {"label": "3️⃣ Request a Resource", "value": "3"},
            {"label": "4️⃣ Trending Requests", "value": "4"},
            {"label": "5️⃣ Help", "value": "5"},
        ],
        WELCOME,
    )


def _scheme_response(prefix_title: str | None = None) -> dict:
    title = f"{prefix_title} — Select KTU Scheme" if prefix_title else "📘 Select KTU Scheme"
    return poll_reply(
        title,
        [
            {"label": "1️⃣ 2024 Scheme", "value": "1"},
            {"label": "2️⃣ 2019 Scheme", "value": "2"},
            {"label": "⬅️ Back", "value": "back"},
        ],
        (f"{prefix_title}\n\n" if prefix_title else "")
        + "📘 *Select KTU Scheme*\n1️⃣ 2024 Scheme\n2️⃣ 2019 Scheme\n\nReply 1 or 2.",
    )


async def is_duplicate_message(message_id: str | None, jid: str) -> bool:
    if not message_id:
        return False
    db = get_db()
    try:
        await db.processed_messages.insert_one(
            {
                "message_id": message_id,
                "platform_user_id": jid,
                "created_at": datetime.now(timezone.utc),
            }
        )
        return False
    except DuplicateKeyError:
        return True


async def is_admin_user(jid: str, admin_identity: str | None = None) -> bool:
    phone = normalize_phone(admin_identity or jid)
    if not phone:
        return False
    if phone in ADMINS:
        return True
    db = get_db()
    row = await db.admin_users.find_one(
        {"phone_number": phone, "is_active": True}
    )
    return row is not None


async def log_audit(
    actor_id: str,
    action: str,
    target_type: str | None = None,
    target_id: str | None = None,
    details: dict | None = None,
) -> None:
    db = get_db()
    await db.audit_logs.insert_one(
        {
            "actor_id": actor_id,
            "action": action,
            "target_type": target_type,
            "target_id": target_id,
            "details": details or {},
            "created_at": datetime.now(timezone.utc),
        }
    )


async def save_user(jid: str, name: str | None = None) -> None:
    db = get_db()
    now = datetime.now(timezone.utc)
    update: dict = {
        "$set": {"last_seen_at": now},
        "$setOnInsert": {"platform_user_id": jid, "created_at": now},
    }
    if name is not None:
        update["$set"]["display_name"] = name
    else:
        update["$setOnInsert"]["display_name"] = None
    await db.platform_users.update_one(
        {"platform_user_id": jid}, update, upsert=True
    )


async def get_state(jid: str) -> tuple[dict, bool]:
    """Return (state_dict, expired_bool)."""
    db = get_db()
    row = await db.conversations.find_one({"platform_user_id": jid})
    if not row:
        return {}, False
    state = dict(row.get("state") or {})
    updated_at = row.get("updated_at")
    if (
        updated_at is not None
        and state.get("step", "home") != "home"
        and SESSION_TTL_HOURS > 0
    ):
        if updated_at.tzinfo is None:
            updated_at = updated_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - updated_at > timedelta(hours=SESSION_TTL_HOURS):
            await set_state(jid, {"step": "home"})
            return {"step": "home"}, True
    return state, False


async def set_state(jid: str, state: dict) -> None:
    db = get_db()
    await db.conversations.update_one(
        {"platform_user_id": jid},
        {
            "$set": {"state": state, "updated_at": datetime.now(timezone.utc)},
            "$setOnInsert": {"platform_user_id": jid},
        },
        upsert=True,
    )


async def resource_rows(
    category: str, year: str, branch: str, semester: str, subject: str
) -> list[dict]:
    db = get_db()
    cursor = db.resources.find(
        {
            "category": category,
            "year": year,
            "branch": branch,
            "semester": semester,
            "subject": subject.lower(),
        }
    ).sort("id", 1)
    return await cursor.to_list(length=100)


async def _fulfill_and_build_notifications(
    db, state: dict, res_id: int, resource_title: str, uploader_jid: str
) -> list[dict]:
    """Find distinct waiting students for matching open requests, mark fulfilled, and build notifications."""
    req_filter = {
        "category": state["category"],
        "year": state["year"],
        "branch": state["branch"],
        "semester": state["semester"],
        "subject": state["subject"],
        "status": "open",
    }
    open_reqs = await db.resource_requests.find(req_filter).to_list(length=1000)
    if not open_reqs:
        return []

    distinct_uids: list[str] = []
    seen_uids: set[str] = set()
    for req in open_reqs:
        uid = req.get("platform_user_id")
        if not uid or uid == uploader_jid or uid in seen_uids:
            continue
        seen_uids.add(uid)
        distinct_uids.append(uid)

    await db.resource_requests.update_many(
        req_filter,
        {
            "$set": {
                "status": "fulfilled",
                "fulfilled_resource_id": res_id,
                "fulfilled_at": datetime.now(timezone.utc),
            }
        },
    )

    notifications: list[dict] = []
    cat_upper = state["category"].upper()
    subj_upper = state["subject"].upper()
    for uid in distinct_uids:
        user_doc = await db.platform_users.find_one({"platform_user_id": uid})
        if not user_doc:
            continue
        target_jid = user_doc.get("platform_user_id", "")
        if not target_jid or "@" not in target_jid:
            continue
        notifications.append(
            {
                "notification_id": f"fulfill:{res_id}:{target_jid}",
                "jid": target_jid,
                "resource_id": res_id,
                "resource_title": resource_title,
                "subject": state["subject"],
                "category": state["category"],
                "text": (
                    f"🎉 Good news! A new *{cat_upper}* resource for *{subj_upper}* "
                    f"({resource_title}) is now available.\n"
                    f"Send `{state['category']} {state['subject']}` to get it!"
                ),
            }
        )
    return notifications


async def _admin_jids() -> list[str]:
    phones = set(ADMINS)
    db = get_db()
    cursor = db.admin_users.find({"is_active": True})
    for r in await cursor.to_list(length=200):
        phones.add(r["phone_number"])
    return [f"{ph}@s.whatsapp.net" for ph in sorted(phones) if ph]


async def record_missing_request(
    jid: str, category: str, year: str, branch: str, semester: str, subject: str
) -> list[dict]:
    db = get_db()
    await db.resource_requests.insert_one(
        {
            "platform_user_id": jid,
            "category": category,
            "year": year,
            "branch": branch,
            "semester": semester,
            "subject": subject.lower(),
            "status": "open",
            "created_at": datetime.now(timezone.utc),
        }
    )
    admin_jids = await _admin_jids()
    notice = (
        f"📩 *New Resource Request*\n"
        f"Subject: *{subject.upper()}*\n"
        f"Category: {category.upper()} · {year} · {branch.upper()} · {semester.upper()}"
    )
    return [{"jid": aj, "text": notice} for aj in admin_jids if aj != jid]


async def deliver_resources(jid: str, state: dict, category: str) -> dict:
    rows = await resource_rows(
        category, state["year"], state["branch"], state["semester"], state["subject"]
    )
    if not rows:
        notifications = await record_missing_request(
            jid,
            category,
            state["year"],
            state["branch"],
            state["semester"],
            state["subject"],
        )
        return reply(
            f"⚠️ No {category.upper()} resource is available for *{state['subject'].upper()}* yet.\n\n"
            "Your request has been recorded and admins have been notified. Thank you!",
            notifications=notifications,
        )

    messages: list[dict] = [
        {
            "type": "text",
            "text": (
                f"📚 *{state['subject'].upper()}* — {category.upper()}\n"
                f"{state['branch'].upper()} · {state['semester'].upper()} · {state['year']} Scheme"
            ),
        }
    ]
    storage_root = STORAGE_DIR.resolve()
    delivered_count = 0

    for r in rows:
        if category == "video" and r.get("video_url"):
            messages.append({"type": "text", "text": "🎥 " + r["video_url"]})
            delivered_count += 1
        elif r.get("gridfs_file_id"):
            file_name = r.get("file_name") or "KTU-resource.pdf"
            mime_type = resolve_mime_type(file_name, r.get("mime_type"))
            messages.append(
                {
                    "type": "document",
                    "resource_id": r["id"],
                    "file_name": file_name,
                    "mime_type": mime_type,
                    "caption": state["subject"].upper(),
                }
            )
            delivered_count += 1
        elif r.get("storage_path"):
            path = Path(r["storage_path"]).resolve()
            try:
                path.relative_to(storage_root)
            except ValueError:
                logger.warning("Blocked path outside STORAGE_DIR for resource %s", r.get("id"))
                continue
            if not path.is_file():
                logger.warning("Missing resource file on disk: %s", path)
                continue
            file_name = r.get("file_name") or path.name
            mime_type = resolve_mime_type(file_name, r.get("mime_type"))
            messages.append(
                {
                    "type": "document",
                    "resource_id": r["id"],
                    "path": str(path),
                    "file_name": file_name,
                    "mime_type": mime_type,
                    "caption": state["subject"].upper(),
                }
            )
            delivered_count += 1

    if delivered_count == 0:
        notifications = await record_missing_request(
            jid,
            category,
            state["year"],
            state["branch"],
            state["semester"],
            state["subject"],
        )
        return reply(
            f"⚠️ The stored files for *{state['subject'].upper()}* ({category.upper()}) are currently unavailable.\n\n"
            "A re-upload request has been recorded for the admins.",
            notifications=notifications,
        )

    return {"messages": messages}


def _format_search_results(found: list[tuple[str, str, str, str]]) -> str:
    lines = ["🔎 *Search results*\n"]
    for i, (b, s, c, t) in enumerate(found, 1):
        lines.append(f"{i}. *{c.upper()}* — {t} ({b.upper()}, {s.upper()})")
    lines.append(
        "\nReply with a *number* (1–"
        + str(len(found))
        + ") to select a subject, or type `menu` to return home."
    )
    return "\n".join(lines)


async def _handle_search_flow(
    jid: str, query: str, pending_category: str | None = None
) -> dict:
    found = search_subject(query)
    if not found:
        return reply(
            f"No subject matched *{query}*. Try a subject code (e.g. `pcect205`) or a shorter keyword."
        )
    if len(found) == 1 and pending_category:
        branch, sem, code, title = found[0]
        state = {
            "step": "scheme",
            "branch": branch,
            "semester": sem,
            "subject": code,
            "subject_title": title,
            "pending_category": pending_category,
            "from_search": True,
        }
        await set_state(jid, state)
        return _scheme_response(
            f"📚 {code.upper()} — {title} ({branch.upper()}, {sem.upper()})"
        )

    serialized = [
        {"branch": b, "semester": s, "code": c, "title": t} for b, s, c, t in found
    ]
    await set_state(
        jid,
        {
            "step": "search_select",
            "search_results": serialized,
            "pending_category": pending_category,
        },
    )
    options = [
        {
            "label": f"{i}. {c.upper()} — {t} ({b.upper()}, {s.upper()})"[:100],
            "value": str(i),
        }
        for i, (b, s, c, t) in enumerate(found, 1)
    ]
    options.append({"label": "🏠 Main Menu", "value": "menu"})
    return poll_reply(
        "🔎 Search Results — Select Subject",
        options,
        _format_search_results(found),
    )


def _unlink_storage_path(storage_path: str | None) -> bool:
    if not storage_path:
        return False
    try:
        path = Path(storage_path).resolve()
        path.relative_to(STORAGE_DIR.resolve())
        if path.is_file():
            path.unlink()
            return True
    except Exception as exc:
        logger.warning("Failed to unlink %s: %s", storage_path, exc)
    return False


async def _delete_stored_payload(row: dict) -> bool:
    """Remove either GridFS object or local file for a resource document."""
    removed = False
    if row.get("gridfs_file_id"):
        try:
            bucket = get_gridfs_bucket()
            await bucket.delete(ObjectId(row["gridfs_file_id"]))
            removed = True
        except NoFile:
            logger.info("GridFS file %s already missing", row.get("gridfs_file_id"))
        except Exception as exc:
            logger.warning("Failed to delete GridFS file %s: %s", row.get("gridfs_file_id"), exc)
    if _unlink_storage_path(row.get("storage_path")):
        removed = True
    return removed


async def _handle_admin_command(
    jid: str, raw: str, low: str, actor_phone: str
) -> dict | None:
    db = get_db()

    if low in {"!admin", "admin"}:
        return reply(ADMIN_HELP)

    if low == "!stats":
        users = await db.platform_users.count_documents({})
        resources = await db.resources.count_documents({})
        open_reqs = await db.resource_requests.count_documents({"status": "open"})
        processed = await db.processed_messages.count_documents({})
        return reply(
            f"📊 *Admin statistics*\n"
            f"Users: {users}\n"
            f"Resources: {resources}\n"
            f"Open requests: {open_reqs}\n"
            f"Processed messages: {processed}"
        )

    if low == "!requests":
        cursor = db.resource_requests.aggregate(
            [
                {"$match": {"status": "open"}},
                {
                    "$group": {
                        "_id": {
                            "subject": "$subject",
                            "category": "$category",
                            "year": "$year",
                            "branch": "$branch",
                            "semester": "$semester",
                        },
                        "total": {"$sum": 1},
                    }
                },
                {"$sort": {"total": -1}},
                {"$limit": 20},
            ]
        )
        rows = await cursor.to_list(length=20)
        if not rows:
            return reply("📭 No open missing-resource requests.")
        lines = ["📩 *Open Resource Requests*\n"]
        for i, r in enumerate(rows, 1):
            k = r["_id"]
            lines.append(
                f"{i}. *{k['subject'].upper()}* ({k['category']}) — "
                f"{k['year']} · {k['branch'].upper()} · {k['semester'].upper()} [{r['total']}x]"
            )
        return reply("\n".join(lines))

    if low == "!list" or low.startswith("!list "):
        branch_filter = raw[5:].strip().lower()
        query = {"branch": branch_filter} if branch_filter else {}
        cursor = (
            db.resources.find(query)
            .sort([("year", 1), ("branch", 1), ("semester", 1), ("subject", 1), ("id", 1)])
            .limit(50)
        )
        rows = await cursor.to_list(length=50)
        if not rows:
            return reply("No resources uploaded.")
        lines = ["📚 *Resources*\n"]
        for r in rows:
            lines.append(
                f"#{r['id']} · {r['category']} · {r['year']} · {r['branch']} · "
                f"{r['semester']} · {r['subject']} ({r.get('file_name') or 'file'})"
            )
        return reply("\n".join(lines))

    if low.startswith("!upload "):
        parts = raw.split(maxsplit=5)
        if len(parts) != 6:
            return reply(
                "Usage: `!upload notes 2024 ece sem3 pcect302` then send the PDF as the next message."
            )
        _, cat, year, branch, sem, subject = parts
        cat = cat.lower()
        if cat not in {"notes", "pyq", "model", "video"}:
            return reply("Category must be `notes`, `pyq`, `model`, or `video`.")
        if year not in SCHEMES:
            return reply(f"Year must be one of: {', '.join(SCHEMES)}.")
        if branch.lower() not in BRANCHES:
            return reply(f"Branch must be one of: {', '.join(BRANCHES)}.")
        await set_state(
            jid,
            {
                "step": "await_upload",
                "category": cat,
                "year": year,
                "branch": branch.lower(),
                "semester": sem.lower(),
                "subject": subject.lower(),
            },
        )
        return reply(
            "📎 Send the PDF/document now. For a video resource, send its `https://` URL instead. Send `cancel` to stop."
        )

    if low.startswith("!delete "):
        parts = raw.split(maxsplit=5)
        if len(parts) == 3 and parts[1].lower() == "id" and parts[2].isdigit():
            res_id = int(parts[2])
            row = await db.resources.find_one_and_delete({"id": res_id})
            if not row:
                return reply(f"⚠️ No resource found with ID #{res_id}.")
            removed_file = await _delete_stored_payload(row)
            await log_audit(
                actor_phone,
                "delete_resource_by_id",
                "resource",
                str(res_id),
                {"file_removed": removed_file},
            )
            return reply(f"🗑 Deleted resource #{res_id} (stored file removed: {removed_file}).")

        if len(parts) != 6:
            return reply(
                "Usage: `!delete notes 2024 ece sem3 pcect302` or `!delete id 12`"
            )
        _, cat, year, branch, sem, subject = parts
        filt = {
            "category": cat.lower(),
            "year": year,
            "branch": branch.lower(),
            "semester": sem.lower(),
            "subject": subject.lower(),
        }
        rows = await db.resources.find(filt).to_list(length=500)
        if rows:
            await db.resources.delete_many(filt)
        unlinked = 0
        for r in rows:
            if await _delete_stored_payload(r):
                unlinked += 1
        await log_audit(
            actor_phone,
            "delete_resources",
            "resource",
            subject.lower(),
            {"deleted_rows": len(rows), "files_removed": unlinked},
        )
        return reply(
            f"🗑 Deleted {len(rows)} resource record(s) ({unlinked} file(s) removed from storage)."
        )

    if low.startswith("!broadcast "):
        msg_body = raw[11:].strip()
        if not msg_body:
            return reply("Usage: `!broadcast <message text>`")
        user_count = await db.platform_users.count_documents(
            {"platform_user_id": {"$ne": jid}}
        )
        await set_state(
            jid,
            {"step": "await_broadcast_confirm", "broadcast_text": msg_body},
        )
        return reply(
            f"📢 *Confirm Broadcast*\n\n"
            f"Recipients: *{user_count}* user(s)\n"
            f"Message:\n{msg_body}\n\n"
            "Reply `CONFIRM` to send, or `cancel` to abort."
        )

    if low.startswith("!addadmin "):
        target = normalize_phone(raw[10:])
        if len(target) < 8:
            return reply("Provide a valid international phone number (digits only).")
        await db.admin_users.update_one(
            {"phone_number": target},
            {
                "$set": {"is_active": True, "added_by": actor_phone},
                "$setOnInsert": {
                    "phone_number": target,
                    "created_at": datetime.now(timezone.utc),
                },
            },
            upsert=True,
        )
        await log_audit(actor_phone, "add_admin", "admin_user", target)
        return reply(f"✅ Added admin `{target}`.")

    if low.startswith("!removeadmin "):
        target = normalize_phone(raw[13:])
        if target in ADMINS:
            return reply("⚠️ Cannot remove an admin defined in `WHATSAPP_ADMINS` env.")
        await db.admin_users.update_one(
            {"phone_number": target},
            {"$set": {"is_active": False}},
        )
        await log_audit(actor_phone, "remove_admin", "admin_user", target)
        return reply(f"🗑 Deactivated admin `{target}`.")

    return None


async def process_message(
    jid: str,
    name: str | None,
    text: str,
    admin_identity: str | None = None,
    message_id: str | None = None,
) -> dict:
    if await is_duplicate_message(message_id, jid):
        return {"messages": [], "duplicate": True}

    await save_user(jid, name)
    raw = (text or "").strip()
    low = raw.lower()
    if not raw:
        return reply("Please send a text message or type `menu`.")

    state, expired = await get_state(jid)
    is_admin = await is_admin_user(jid, admin_identity)
    actor_phone = normalize_phone(admin_identity or jid)

    if low in {"hi", "hello", "hey", "start", "/start", "menu", "home"}:
        await set_state(jid, {"step": "home"})
        return _welcome_response()

    if low in {"help", "/help"}:
        return reply(HELP)

    if low == "cancel" and state.get("step") in {
        "await_upload",
        "await_broadcast_confirm",
    }:
        await set_state(jid, {"step": "home"})
        return reply("Operation cancelled. Type `menu` for the main menu.")

    if low in {"back", "0"}:
        step = state.get("step", "home")
        if step in {"await_upload", "await_broadcast_confirm"}:
            await set_state(jid, {"step": "home"})
            return reply("Operation cancelled.\n\n" + WELCOME)
        if state.get("from_search") and step == "scheme":
            await set_state(jid, {"step": "home"})
            return _welcome_response()
        previous = {
            "scheme": "home",
            "semester": "scheme",
            "branch": "semester",
            "subject": "branch",
            "category": "subject",
            "search_select": "home",
        }
        new_step = previous.get(step, "home")
        state["step"] = new_step
        await set_state(jid, state)
        return await prompt_for_state(state)

    if low.startswith("search "):
        query = raw[7:].strip()
        if not query:
            return reply("Send `search` followed by a subject name or code.")
        return await _handle_search_flow(jid, query)

    for prefix, cat in (
        ("notes ", "notes"),
        ("pyq ", "pyq"),
        ("pyqs ", "pyq"),
        ("model ", "model"),
        ("videos ", "video"),
        ("video ", "video"),
    ):
        if low.startswith(prefix):
            query = raw[len(prefix) :].strip()
            if query:
                return await _handle_search_flow(jid, query, pending_category=cat)

    if low == "trending":
        return await _trending_reply()

    if is_admin and low.startswith("!"):
        admin_resp = await _handle_admin_command(jid, raw, low, actor_phone)
        if admin_resp is not None:
            return admin_resp

    if state.get("step") == "await_upload":
        if state.get("category") == "video" and raw.startswith(("http://", "https://")):
            db = get_db()
            try:
                res_id = await next_sequence(db, "resources")
                await db.resources.insert_one(
                    {
                        "id": res_id,
                        "category": state["category"],
                        "year": state["year"],
                        "branch": state["branch"],
                        "semester": state["semester"],
                        "subject": state["subject"],
                        "storage_path": None,
                        "file_name": "Video link",
                        "mime_type": None,
                        "file_size": None,
                        "file_sha256": None,
                        "video_url": raw,
                        "uploaded_by": actor_phone,
                        "created_at": datetime.now(timezone.utc),
                    }
                )
                notifications = await _fulfill_and_build_notifications(
                    db, state, res_id, "Video link", jid
                )
            except DuplicateKeyError:
                await set_state(jid, {"step": "home"})
                return reply("⚠️ That video URL is already saved for this subject.")
            await log_audit(
                actor_phone,
                "upload_video",
                "resource",
                state["subject"],
                {"url": raw, "notified_students": len(notifications)},
            )
            await set_state(jid, {"step": "home"})
            return reply("✅ Video link saved.", notifications=notifications or None)
        return reply(
            "Waiting for the PDF/document. Send it as a WhatsApp document, or type `cancel`."
        )

    if state.get("step") == "await_broadcast_confirm":
        if raw == "CONFIRM" and is_admin:
            msg_body = state.get("broadcast_text", "")
            db = get_db()
            rows = await db.platform_users.find(
                {"platform_user_id": {"$ne": jid}}
            ).to_list(length=5000)
            notifications = [
                {"jid": r["platform_user_id"], "text": f"📢 *Announcement*\n\n{msg_body}"}
                for r in rows
            ]
            await log_audit(
                actor_phone,
                "broadcast",
                "platform_users",
                str(len(notifications)),
                {"preview": msg_body[:120]},
            )
            await set_state(jid, {"step": "home"})
            return reply(
                f"✅ Broadcast queued for {len(notifications)} user(s).",
                notifications=notifications,
            )
        await set_state(jid, {"step": "home"})
        return reply("Broadcast cancelled. (Reply exact `CONFIRM` next time to send.)")

    if expired:
        return reply("⏳ Your previous session timed out. Starting fresh!\n\n" + WELCOME)

    step = state.get("step", "home")

    if step == "home":
        if low in {"1", "notes", "resources", "get notes", "get notes / pyqs"}:
            new_state = {"step": "scheme"}
            await set_state(jid, new_state)
            return await prompt_for_state(new_state)
        if low in {"2", "search"}:
            return reply(
                "Send `search` followed by a subject name or code. Example: `search network theory`."
            )
        if low in {"3", "request"}:
            return reply(
                "To request a missing resource, select the subject via *1 → scheme → semester → branch → subject*, then choose *5. Request this resource*."
            )
        if low == "4":
            return await _trending_reply()
        if low in {"5", "about"}:
            return reply(HELP)
        if low == "admin" and is_admin:
            return reply(ADMIN_HELP)
        if len(raw) >= 3:
            found = search_subject(raw)
            if found:
                return await _handle_search_flow(jid, raw)
        return _welcome_response()

    if step == "search_select":
        results = state.get("search_results", [])
        if raw.isdigit():
            idx = int(raw)
            if 1 <= idx <= len(results):
                picked = results[idx - 1]
                new_state = {
                    "step": "scheme",
                    "branch": picked["branch"],
                    "semester": picked["semester"],
                    "subject": picked["code"],
                    "subject_title": picked["title"],
                    "pending_category": state.get("pending_category"),
                    "from_search": True,
                }
                await set_state(jid, new_state)
                return _scheme_response(
                    f"📚 {picked['code'].upper()} — {picked['title']} "
                    f"({picked['branch'].upper()}, {picked['semester'].upper()})"
                )
        return reply(
            f"Please reply with a number from 1 to {len(results)}, or type `menu`."
        )

    if step == "scheme":
        year = raw.lower().replace("scheme", "").strip()
        year = {"1": "2024", "2": "2019"}.get(year, year)
        if year not in SCHEMES:
            return reply("Choose a valid scheme:\n1️⃣ 2024 Scheme\n2️⃣ 2019 Scheme")
        state["year"] = year
        if state.get("from_search") and state.get("subject"):
            pending_cat = state.pop("pending_category", None)
            if pending_cat:
                state["step"] = "category"
                await set_state(jid, state)
                return await deliver_resources(jid, state, pending_cat)
            state["step"] = "category"
            await set_state(jid, state)
            return await prompt_for_state(state)
        state["step"] = "semester"
        await set_state(jid, state)
        return await prompt_for_state(state)

    if step == "semester":
        match = re.search(r"\b([1-8])\b", raw) or re.search(r"([1-8])", raw)
        if not match:
            return reply("Choose a valid semester from 1 to 8 (e.g. `3` or `Semester 3`).")
        state.update(step="branch", semester=f"sem{int(match.group(1))}")
        await set_state(jid, state)
        return await prompt_for_state(state)

    if step == "branch":
        branch = BRANCH_ALIASES.get(low)
        if not branch:
            return reply(
                "Choose a valid branch: `cse`, `ece`, `eee`, `ice`, `me`, or `civil` (or 1–6)."
            )
        state.update(step="subject", branch=branch)
        await set_state(jid, state)
        return await prompt_for_state(state)

    if step == "subject":
        subjects = subject_rows(state["branch"], state["semester"])
        matched = match_subject_in_list(raw, subjects)
        if not matched:
            return reply(
                "I couldn't match that subject. Reply with its list *number*, subject *code*, or *name*, or type `back`."
            )
        code, title = matched
        state.update(step="category", subject=code, subject_title=title)
        await set_state(jid, state)
        return await prompt_for_state(state)

    if step == "category":
        if low in {"5", "request", "request this resource"}:
            notifications = await record_missing_request(
                jid,
                "requested",
                state["year"],
                state["branch"],
                state["semester"],
                state["subject"],
            )
            return reply(
                "📩 Your resource request has been recorded and admins have been notified. Thank you!",
                notifications=notifications,
            )
        category = CATEGORY_ALIASES.get(low)
        if category not in {"notes", "pyq", "model", "video"}:
            return reply(
                "Choose 1 Notes, 2 PYQ, 3 Model Papers, 4 Videos, or 5 Request Resource."
            )
        result = await deliver_resources(jid, state, category)
        state["step"] = "category"
        await set_state(jid, state)
        return result

    return _welcome_response()


async def _trending_reply() -> dict:
    db = get_db()
    rows = await db.resource_requests.aggregate(
        [
            {"$group": {"_id": "$subject", "total": {"$sum": 1}}},
            {"$sort": {"total": -1}},
            {"$limit": 10},
        ]
    ).to_list(length=10)
    text = (
        "📈 *Trending requests*\n\n"
        + (
            "\n".join(
                f"{i}. {r['_id'].upper()} — {r['total']}"
                for i, r in enumerate(rows, 1)
            )
            if rows
            else "No requests yet."
        )
    )
    return reply(text)


async def prompt_for_state(state: dict) -> dict:
    step = state.get("step")
    if step == "scheme":
        return _scheme_response()
    if step == "semester":
        options = [
            {"label": f"{i}️⃣ Semester {i}", "value": str(i)} for i in range(1, 9)
        ]
        options.append({"label": "⬅️ Back", "value": "back"})
        fallback = (
            f"📖 *Select Semester* — {state['year']} Scheme\n"
            + "\n".join(f"{i}️⃣ Semester {i}" for i in range(1, 9))
        )
        return poll_reply(
            f"📖 Select Semester ({state['year']} Scheme)", options, fallback
        )
    if step == "branch":
        options = [
            {"label": "1. CSE (cse)", "value": "1"},
            {"label": "2. ECE (ece)", "value": "2"},
            {"label": "3. EEE (eee)", "value": "3"},
            {"label": "4. ICE (ice)", "value": "4"},
            {"label": "5. ME (me)", "value": "5"},
            {"label": "6. Civil (civil)", "value": "6"},
            {"label": "⬅️ Back", "value": "back"},
        ]
        fallback = (
            "🏫 *Select Branch*\n"
            "1. CSE (`cse`)\n2. ECE (`ece`)\n3. EEE (`eee`)\n"
            "4. ICE (`ice`)\n5. ME (`me`)\n6. Civil (`civil`)\n\n"
            "Reply with a number or branch code."
        )
        return poll_reply("🏫 Select Branch", options, fallback)
    if step == "subject":
        subjects = subject_rows(state["branch"], state["semester"])
        lines = [
            f"📚 *{state['branch'].upper()} — {state['semester'].upper()} subjects*\n"
        ]
        options: list[dict] = []
        for i, item in enumerate(subjects, 1):
            code, title = parse_subject(item)
            lines.append(f"{i}. {code.upper()} — {title}")
            options.append(
                {"label": f"{i}. {code.upper()} — {title}"[:100], "value": str(i)}
            )
        options.append({"label": "⬅️ Back", "value": "back"})
        lines.append("\nReply with the *number*, subject *code*, or *name*, or `back`.")
        return poll_reply(
            f"📚 {state['branch'].upper()} {state['semester'].upper()} — Select Subject",
            options,
            "\n".join(lines),
        )
    if step == "category":
        code = state.get("subject", "").upper()
        title = state.get("subject_title", code)
        options = [
            {"label": "1️⃣ Notes", "value": "1"},
            {"label": "2️⃣ PYQ", "value": "2"},
            {"label": "3️⃣ Model Papers", "value": "3"},
            {"label": "4️⃣ Videos", "value": "4"},
            {"label": "5️⃣ Request this resource", "value": "5"},
            {"label": "⬅️ Back", "value": "back"},
        ]
        fallback = (
            f"📚 *{code}* — {title}\n\n"
            "Choose resource:\n"
            "1️⃣ Notes\n2️⃣ PYQ\n3️⃣ Model Papers\n4️⃣ Videos\n5️⃣ Request this resource"
        )
        return poll_reply(f"📚 {code} — Choose Resource", options, fallback)
    return _welcome_response()


async def verify_upload_pending(jid: str, admin_identity: str | None = None) -> dict:
    """Validate admin privilege and await_upload state BEFORE writing bytes to disk."""
    if not await is_admin_user(jid, admin_identity):
        raise PermissionError("Sender is not an authorized admin")
    state, expired = await get_state(jid)
    if expired or state.get("step") != "await_upload":
        raise PermissionError("No upload is currently pending for this admin")
    return state


async def save_uploaded_file(
    jid: str,
    filename: str,
    file_path: str | None,
    mime_type: str,
    file_size: int,
    file_sha256: str,
    state: dict,
    admin_identity: str | None = None,
    gridfs_file_id: str | None = None,
) -> dict:
    actor_phone = normalize_phone(admin_identity or jid)
    db = get_db()
    res_id = await next_sequence(db, "resources")
    await db.resources.insert_one(
        {
            "id": res_id,
            "category": state["category"],
            "year": state["year"],
            "branch": state["branch"],
            "semester": state["semester"],
            "subject": state["subject"],
            "storage_path": file_path,
            "gridfs_file_id": gridfs_file_id,
            "file_name": filename,
            "mime_type": mime_type,
            "file_size": file_size,
            "file_sha256": file_sha256,
            "video_url": None,
            "uploaded_by": actor_phone,
            "created_at": datetime.now(timezone.utc),
        }
    )
    notifications = await _fulfill_and_build_notifications(
        db, state, res_id, filename, jid
    )
    await log_audit(
        actor_phone,
        "upload_file",
        "resource",
        state["subject"],
        {
            "file_name": filename,
            "category": state["category"],
            "size": file_size,
            "notified_students": len(notifications),
        },
    )
    await set_state(jid, {"step": "home"})
    return reply(
        f"✅ Saved *{filename}* for {state['subject'].upper()}.",
        notifications=notifications or None,
    )
