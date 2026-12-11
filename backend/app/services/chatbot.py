import json
import logging
import mimetypes
import re
from datetime import datetime, timezone, timedelta
from pathlib import Path

import asyncpg

from app.config import ADMINS, SESSION_TTL_HOURS, STORAGE_DIR
from app.core.catalog import (
    BRANCHES,
    CATEGORIES,
    SCHEMES,
    match_subject_in_list,
    parse_subject,
    search_subject,
    subject_rows,
)
from app.database.db import get_pool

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


def reply(*texts: str, notifications: list[dict] | None = None) -> dict:
    payload: dict = {
        "messages": [{"type": "text", "text": t} for t in texts if t]
    }
    if notifications:
        payload["notifications"] = notifications
    return payload


async def is_duplicate_message(message_id: str | None, jid: str) -> bool:
    if not message_id:
        return False
    p = get_pool()
    async with p.acquire() as c:
        row = await c.fetchrow(
            """
            INSERT INTO processed_messages(message_id, platform_user_id)
            VALUES($1, $2)
            ON CONFLICT (message_id) DO NOTHING
            RETURNING message_id
            """,
            message_id,
            jid,
        )
    return row is None


async def is_admin_user(jid: str, admin_identity: str | None = None) -> bool:
    phone = normalize_phone(admin_identity or jid)
    if not phone:
        return False
    if phone in ADMINS:
        return True
    p = get_pool()
    async with p.acquire() as c:
        active = await c.fetchval(
            "SELECT is_active FROM admin_users WHERE phone_number = $1", phone
        )
    return bool(active)


async def log_audit(
    actor_id: str,
    action: str,
    target_type: str | None = None,
    target_id: str | None = None,
    details: dict | None = None,
) -> None:
    p = get_pool()
    async with p.acquire() as c:
        await c.execute(
            """
            INSERT INTO audit_logs(actor_id, action, target_type, target_id, details)
            VALUES($1, $2, $3, $4, $5::jsonb)
            """,
            actor_id,
            action,
            target_type,
            target_id,
            json.dumps(details or {}),
        )


async def save_user(jid: str, name: str | None = None) -> None:
    p = get_pool()
    async with p.acquire() as c:
        await c.execute(
            """
            INSERT INTO platform_users(platform_user_id, display_name)
            VALUES($1, $2)
            ON CONFLICT(platform_user_id) DO UPDATE SET
                display_name = COALESCE(EXCLUDED.display_name, platform_users.display_name),
                last_seen_at = NOW()
            """,
            jid,
            name,
        )


async def get_state(jid: str) -> tuple[dict, bool]:
    """Return (state_dict, expired_bool)."""
    p = get_pool()
    async with p.acquire() as c:
        row = await c.fetchrow(
            "SELECT state, updated_at FROM conversations WHERE platform_user_id = $1",
            jid,
        )
    if not row:
        return {}, False
    state = dict(row["state"]) if row["state"] else {}
    updated_at = row["updated_at"]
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
    p = get_pool()
    async with p.acquire() as c:
        await c.execute(
            """
            INSERT INTO conversations(platform_user_id, state)
            VALUES($1, $2::jsonb)
            ON CONFLICT(platform_user_id) DO UPDATE SET
                state = EXCLUDED.state,
                updated_at = NOW()
            """,
            jid,
            json.dumps(state),
        )


async def resource_rows(
    category: str, year: str, branch: str, semester: str, subject: str
):
    p = get_pool()
    async with p.acquire() as c:
        return await c.fetch(
            """
            SELECT id, storage_path, file_name, mime_type, video_url
            FROM resources
            WHERE category = $1 AND year = $2 AND branch = $3 AND semester = $4 AND subject = $5
            ORDER BY id
            """,
            category,
            year,
            branch,
            semester,
            subject.lower(),
        )


async def _admin_jids() -> list[str]:
    phones = set(ADMINS)
    p = get_pool()
    async with p.acquire() as c:
        rows = await c.fetch(
            "SELECT phone_number FROM admin_users WHERE is_active = TRUE"
        )
        for r in rows:
            phones.add(r["phone_number"])
    return [f"{ph}@s.whatsapp.net" for ph in sorted(phones) if ph]


async def record_missing_request(
    jid: str, category: str, year: str, branch: str, semester: str, subject: str
) -> list[dict]:
    p = get_pool()
    async with p.acquire() as c:
        await c.execute(
            """
            INSERT INTO resource_requests(platform_user_id, category, year, branch, semester, subject)
            VALUES($1, $2, $3, $4, $5, $6)
            """,
            jid,
            category,
            year,
            branch,
            semester,
            subject.lower(),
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
        if category == "video" and r["video_url"]:
            messages.append({"type": "text", "text": "🎥 " + r["video_url"]})
            delivered_count += 1
        elif r["storage_path"]:
            path = Path(r["storage_path"]).resolve()
            try:
                path.relative_to(storage_root)
            except ValueError:
                logger.warning("Blocked path outside STORAGE_DIR for resource %s", r["id"])
                continue
            if not path.is_file():
                logger.warning("Missing resource file on disk: %s", path)
                continue
            file_name = r["file_name"] or path.name
            mime_type = resolve_mime_type(file_name, r["mime_type"])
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
        return reply(
            f"📚 *{code.upper()}* — {title} ({branch.upper()}, {sem.upper()})\n\n"
            "📘 *Select KTU Scheme*\n1️⃣ 2024 Scheme\n2️⃣ 2019 Scheme\n\nReply 1 or 2."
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
    return reply(_format_search_results(found))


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


async def _handle_admin_command(
    jid: str, raw: str, low: str, actor_phone: str
) -> dict | None:
    if low in {"!admin", "admin"}:
        return reply(ADMIN_HELP)

    if low == "!stats":
        p = get_pool()
        async with p.acquire() as c:
            users = await c.fetchval("SELECT COUNT(*) FROM platform_users")
            resources = await c.fetchval("SELECT COUNT(*) FROM resources")
            open_reqs = await c.fetchval(
                "SELECT COUNT(*) FROM resource_requests WHERE status = 'open'"
            )
            processed = await c.fetchval("SELECT COUNT(*) FROM processed_messages")
        return reply(
            f"📊 *Admin statistics*\n"
            f"Users: {users}\n"
            f"Resources: {resources}\n"
            f"Open requests: {open_reqs}\n"
            f"Processed messages: {processed}"
        )

    if low == "!requests":
        p = get_pool()
        async with p.acquire() as c:
            rows = await c.fetch(
                """
                SELECT subject, category, year, branch, semester, COUNT(*) AS total
                FROM resource_requests
                WHERE status = 'open'
                GROUP BY subject, category, year, branch, semester
                ORDER BY total DESC
                LIMIT 20
                """
            )
        if not rows:
            return reply("📭 No open missing-resource requests.")
        lines = ["📩 *Open Resource Requests*\n"]
        for i, r in enumerate(rows, 1):
            lines.append(
                f"{i}. *{r['subject'].upper()}* ({r['category']}) — "
                f"{r['year']} · {r['branch'].upper()} · {r['semester'].upper()} [{r['total']}x]"
            )
        return reply("\n".join(lines))

    if low == "!list" or low.startswith("!list "):
        branch_filter = raw[5:].strip().lower()
        p = get_pool()
        async with p.acquire() as c:
            if branch_filter:
                rows = await c.fetch(
                    """
                    SELECT id, category, year, branch, semester, subject, file_name
                    FROM resources
                    WHERE branch = $1
                    ORDER BY year, branch, semester, subject, id
                    LIMIT 50
                    """,
                    branch_filter,
                )
            else:
                rows = await c.fetch(
                    """
                    SELECT id, category, year, branch, semester, subject, file_name
                    FROM resources
                    ORDER BY year, branch, semester, subject, id
                    LIMIT 50
                    """
                )
        if not rows:
            return reply("No resources uploaded.")
        lines = ["📚 *Resources*\n"]
        for r in rows:
            lines.append(
                f"#{r['id']} · {r['category']} · {r['year']} · {r['branch']} · "
                f"{r['semester']} · {r['subject']} ({r['file_name'] or 'file'})"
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
        p = get_pool()
        if len(parts) == 3 and parts[1].lower() == "id" and parts[2].isdigit():
            res_id = int(parts[2])
            async with p.acquire() as c:
                row = await c.fetchrow(
                    "DELETE FROM resources WHERE id = $1 RETURNING id, storage_path",
                    res_id,
                )
            if not row:
                return reply(f"⚠️ No resource found with ID #{res_id}.")
            removed_file = _unlink_storage_path(row["storage_path"])
            await log_audit(
                actor_phone,
                "delete_resource_by_id",
                "resource",
                str(res_id),
                {"file_unlinked": removed_file},
            )
            return reply(f"🗑 Deleted resource #{res_id} (disk file removed: {removed_file}).")

        if len(parts) != 6:
            return reply(
                "Usage: `!delete notes 2024 ece sem3 pcect302` or `!delete id 12`"
            )
        _, cat, year, branch, sem, subject = parts
        async with p.acquire() as c:
            rows = await c.fetch(
                """
                DELETE FROM resources
                WHERE category = $1 AND year = $2 AND branch = $3 AND semester = $4 AND subject = $5
                RETURNING id, storage_path
                """,
                cat.lower(),
                year,
                branch.lower(),
                sem.lower(),
                subject.lower(),
            )
        unlinked = sum(1 for r in rows if _unlink_storage_path(r["storage_path"]))
        await log_audit(
            actor_phone,
            "delete_resources",
            "resource",
            subject.lower(),
            {"deleted_rows": len(rows), "files_unlinked": unlinked},
        )
        return reply(
            f"🗑 Deleted {len(rows)} resource record(s) ({unlinked} file(s) removed from disk)."
        )

    if low.startswith("!broadcast "):
        msg_body = raw[11:].strip()
        if not msg_body:
            return reply("Usage: `!broadcast <message text>`")
        p = get_pool()
        async with p.acquire() as c:
            user_count = await c.fetchval(
                "SELECT COUNT(*) FROM platform_users WHERE platform_user_id <> $1", jid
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
        p = get_pool()
        async with p.acquire() as c:
            await c.execute(
                """
                INSERT INTO admin_users(phone_number, added_by, is_active)
                VALUES($1, $2, TRUE)
                ON CONFLICT(phone_number) DO UPDATE SET is_active = TRUE, added_by = $2
                """,
                target,
                actor_phone,
            )
        await log_audit(actor_phone, "add_admin", "admin_user", target)
        return reply(f"✅ Added admin `{target}`.")

    if low.startswith("!removeadmin "):
        target = normalize_phone(raw[13:])
        if target in ADMINS:
            return reply("⚠️ Cannot remove an admin defined in `WHATSAPP_ADMINS` env.")
        p = get_pool()
        async with p.acquire() as c:
            await c.execute(
                "UPDATE admin_users SET is_active = FALSE WHERE phone_number = $1",
                target,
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
        return reply(WELCOME)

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
            return reply(WELCOME)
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
            p = get_pool()
            try:
                async with p.acquire() as c:
                    await c.execute(
                        """
                        INSERT INTO resources(category, year, branch, semester, subject, video_url, file_name, uploaded_by)
                        VALUES($1, $2, $3, $4, $5, $6, 'Video link', $7)
                        """,
                        state["category"],
                        state["year"],
                        state["branch"],
                        state["semester"],
                        state["subject"],
                        raw,
                        actor_phone,
                    )
                    await c.execute(
                        """
                        UPDATE resource_requests
                        SET status = 'fulfilled'
                        WHERE category = $1 AND year = $2 AND branch = $3 AND semester = $4 AND subject = $5 AND status = 'open'
                        """,
                        state["category"],
                        state["year"],
                        state["branch"],
                        state["semester"],
                        state["subject"],
                    )
            except asyncpg.UniqueViolationError:
                await set_state(jid, {"step": "home"})
                return reply("⚠️ That video URL is already saved for this subject.")
            await log_audit(
                actor_phone,
                "upload_video",
                "resource",
                state["subject"],
                {"url": raw},
            )
            await set_state(jid, {"step": "home"})
            return reply("✅ Video link saved.")
        return reply(
            "Waiting for the PDF/document. Send it as a WhatsApp document, or type `cancel`."
        )

    if state.get("step") == "await_broadcast_confirm":
        if raw == "CONFIRM" and is_admin:
            msg_body = state.get("broadcast_text", "")
            p = get_pool()
            async with p.acquire() as c:
                rows = await c.fetch(
                    "SELECT platform_user_id FROM platform_users WHERE platform_user_id <> $1",
                    jid,
                )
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
        # Direct subject search fallback from home
        if len(raw) >= 3:
            found = search_subject(raw)
            if found:
                return await _handle_search_flow(jid, raw)
        return reply(WELCOME)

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
                return reply(
                    f"📚 *{picked['code'].upper()}* — {picked['title']} "
                    f"({picked['branch'].upper()}, {picked['semester'].upper()})\n\n"
                    "📘 *Select KTU Scheme*\n1️⃣ 2024 Scheme\n2️⃣ 2019 Scheme\n\nReply 1 or 2."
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

    return reply(WELCOME)


async def _trending_reply() -> dict:
    p = get_pool()
    async with p.acquire() as c:
        rows = await c.fetch(
            "SELECT subject, COUNT(*) AS total FROM resource_requests GROUP BY subject ORDER BY total DESC LIMIT 10"
        )
    text = (
        "📈 *Trending requests*\n\n"
        + (
            "\n".join(
                f"{i}. {r['subject'].upper()} — {r['total']}"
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
        return reply(
            "📘 *Select KTU Scheme*\n1️⃣ 2024 Scheme\n2️⃣ 2019 Scheme\n\nReply 1 or 2."
        )
    if step == "semester":
        return reply(
            f"📖 *Select Semester* — {state['year']} Scheme\n"
            + "\n".join(f"{i}️⃣ Semester {i}" for i in range(1, 9))
        )
    if step == "branch":
        return reply(
            "🏫 *Select Branch*\n"
            "1. CSE (`cse`)\n2. ECE (`ece`)\n3. EEE (`eee`)\n"
            "4. ICE (`ice`)\n5. ME (`me`)\n6. Civil (`civil`)\n\n"
            "Reply with a number or branch code."
        )
    if step == "subject":
        subjects = subject_rows(state["branch"], state["semester"])
        lines = [
            f"📚 *{state['branch'].upper()} — {state['semester'].upper()} subjects*\n"
        ]
        lines.extend(
            f"{i}. {parse_subject(item)[0].upper()} — {parse_subject(item)[1]}"
            for i, item in enumerate(subjects, 1)
        )
        lines.append("\nReply with the *number*, subject *code*, or *name*, or `back`.")
        return reply("\n".join(lines))
    if step == "category":
        code = state.get("subject", "").upper()
        title = state.get("subject_title", code)
        return reply(
            f"📚 *{code}* — {title}\n\n"
            "Choose resource:\n"
            "1️⃣ Notes\n2️⃣ PYQ\n3️⃣ Model Papers\n4️⃣ Videos\n5️⃣ Request this resource"
        )
    return reply(WELCOME)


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
    file_path: str,
    mime_type: str,
    file_size: int,
    file_sha256: str,
    state: dict,
    admin_identity: str | None = None,
) -> dict:
    actor_phone = normalize_phone(admin_identity or jid)
    p = get_pool()
    async with p.acquire() as c:
        await c.execute(
            """
            INSERT INTO resources(
                category, year, branch, semester, subject,
                storage_path, file_name, mime_type, file_size, file_sha256, uploaded_by
            )
            VALUES($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11)
            """,
            state["category"],
            state["year"],
            state["branch"],
            state["semester"],
            state["subject"],
            file_path,
            filename,
            mime_type,
            file_size,
            file_sha256,
            actor_phone,
        )
        await c.execute(
            """
            UPDATE resource_requests
            SET status = 'fulfilled'
            WHERE category = $1 AND year = $2 AND branch = $3 AND semester = $4 AND subject = $5 AND status = 'open'
            """,
            state["category"],
            state["year"],
            state["branch"],
            state["semester"],
            state["subject"],
        )
    await log_audit(
        actor_phone,
        "upload_file",
        "resource",
        state["subject"],
        {"file_name": filename, "category": state["category"], "size": file_size},
    )
    await set_state(jid, {"step": "home"})
    return reply(f"✅ Saved *{filename}* for {state['subject'].upper()}.")
