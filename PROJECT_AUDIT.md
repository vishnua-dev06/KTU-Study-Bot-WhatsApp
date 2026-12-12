# KTU Study Bot (WhatsApp-Only) — Initial Audit (Historical Baseline)

> [!NOTE]
> **Historical Baseline Document:** This audit captured the initial codebase state prior to refactoring. Since this audit, the project was migrated to **MongoDB + GridFS**, interactive WhatsApp menus, persistent `whatsapp_auth` synchronization with `401` recovery, and **40 automated tests** (`20` Python + `20` Node.js). See [ARCHITECTURE.md](ARCHITECTURE.md), [TEST_REPORT.md](TEST_REPORT.md), and [FINAL_OPEN_SOURCE_READINESS_REPORT.md](FINAL_OPEN_SOURCE_READINESS_REPORT.md) for the current state.

**Audit Date:** 2026-12-11  
**Source Archive:** `KTU-Study-Bot-WhatsApp.zip` (preserved unmodified)  
**Extracted Workspace:** `C:\Users\vishn\.gemini\antigravity\scratch\KTU-Study-Bot-WhatsApp\KTU-Study-Bot-WhatsApp`

---

## 1. Executive Summary

`KTU-Study-Bot-WhatsApp` is an early-stage foundation migrating a legacy Telegram/Pyrogram KTU Study Bot to a WhatsApp-only architecture. It cleanly separates WhatsApp communication (`whatsapp-gateway/`, Node.js + `@whiskeysockets/baileys`) from business logic and persistence (`backend/`, Python + FastAPI + `asyncpg`/PostgreSQL), while preserving the original KTU subject catalogues (`data/`).

However, **the project is not production-ready**. Static inspection and isolated runtime tests revealed a **runtime crash (`NameError`) in subject search**, **unimplemented navigation promises** in the welcome/help text, **in-memory-only message deduplication**, **plaintext local session storage**, **missing rate limiting**, **orphaned disk files on resource deletion**, **shared-filesystem coupling** between gateway and backend, **no Docker/migration tooling**, and **no automated test suite**.

---

## 2. Extracted Directory Structure

```text
KTU-Study-Bot-WhatsApp/
├── .env.example
├── .gitignore
├── LICENSE
├── MIGRATION_NOTES.md
├── README.md
├── requirements.txt
├── backend/
│   ├── requirements.txt
│   └── app/
│       ├── __init__.py
│       ├── config.py
│       ├── api/
│       │   ├── __init__.py
│       │   └── main.py
│       ├── core/
│       │   ├── __init__.py
│       │   └── catalog.py
│       ├── database/
│       │   ├── __init__.py
│       │   └── db.py
│       └── services/
│           ├── __init__.py
│           └── chatbot.py
├── data/
│   ├── __init__.py
│   ├── civil.py
│   ├── cse.py
│   ├── ece.py
│   ├── eee.py
│   ├── ice.py
│   ├── me.py
│   └── sample.pu
├── storage/
│   └── .gitkeep
└── whatsapp-gateway/
    ├── .env.example
    ├── .gitignore
    ├── package.json
    └── src/
        ├── backendClient.js
        ├── connection.js
        ├── index.js
        └── messageHandler.js
```

---

## 3. Complete Technology Stack

| Layer | Technology | Declared Version / Constraint |
| :--- | :--- | :--- |
| **WhatsApp Gateway** | Node.js (ESM) | `>=20` (tested syntax on `v26.13.0`) |
| **WhatsApp Protocol** | `@whiskeysockets/baileys` | `^6.7.18` (unofficial WhatsApp Web API) |
| **Gateway Logging / QR** | `pino`, `qrcode-terminal`, `dotenv` | `^9.4.0`, `^0.12.0`, `^16.4.5` |
| **Backend API** | Python + FastAPI + Uvicorn | Python 3.11+ rec. (tested `3.12.10`), `fastapi>=0.115,<1`, `uvicorn[standard]>=0.30,<1` |
| **Validation / Forms** | Pydantic, `python-multipart`, `python-dotenv` | `pydantic>=2.7,<3`, `python-multipart>=0.0.9,<1`, `python-dotenv>=1,<2` |
| **Database** | PostgreSQL + `asyncpg` | `asyncpg>=0.29,<1` (no `psql` or live DB available locally) |
| **Subject Catalogue** | Static Python dictionaries (`data/*.py`) | 6 branches, 8 semesters each |

---

## 4. Architecture Explanation

1. **WhatsApp Gateway (`whatsapp-gateway/`)**: Connects to WhatsApp via Baileys `useMultiFileAuthState('./auth_info_baileys')`, prints a terminal QR on first pair, filters out group chats (`@g.us`), `status@broadcast`, and `fromMe` messages, and forwards private text messages (`POST /internal/message`) or downloaded documents (`POST /internal/upload`) to FastAPI using a shared `INTERNAL_API_TOKEN` Bearer header.
2. **Python Backend (`backend/`)**: Exposes `/health`, `/internal/message`, and `/internal/upload`. Authenticates internal requests via `secrets.compare_digest`, persists users and conversation state in PostgreSQL, queries `data/` for subject catalogues, stores uploaded files under `STORAGE_DIR/resources/`, and returns a JSON array of `{type: "text" | "document", ...}` responses for the gateway to deliver.
3. **Database**: PostgreSQL via `asyncpg` connection pool (`min_size=1`, `max_size=10`), storing `platform_users`, `resources`, `resource_requests`, and `conversations` (JSONB state).

---

## 5. File-by-File Responsibility

| File | Responsibility |
| :--- | :--- |
| `whatsapp-gateway/src/index.js` | Validates `INTERNAL_API_TOKEN`, registers `SIGINT`/`SIGTERM` handlers, starts WhatsApp gateway. |
| `whatsapp-gateway/src/connection.js` | Manages Baileys socket, QR generation, `creds.update`, 3s reconnect timer, and registers message handler. |
| `whatsapp-gateway/src/messageHandler.js` | Filters private chats, in-memory dedup (`seen` Set), downloads document media, calls backend, sends text/document replies. |
| `whatsapp-gateway/src/backendClient.js` | `fetch`-based HTTP client for `/internal/message` (30s timeout) and `/internal/upload` (60s timeout). |
| `backend/app/config.py` | Loads `.env` from repo root; exports `DATABASE_URL`, `INTERNAL_API_TOKEN`, `ADMINS`, `STORAGE_DIR`, `MAX_UPLOAD_MB`. |
| `backend/app/api/main.py` | FastAPI app, Bearer auth, `/health`, `/internal/message`, `/internal/upload` (extension & size checks, file write). |
| `backend/app/database/db.py` | `asyncpg` pool lifecycle and inline `CREATE TABLE IF NOT EXISTS` / `ALTER TABLE` schema setup. |
| `backend/app/core/catalog.py` | Imports `data.DATA`, defines `BRANCHES`, `SCHEMES`, `CATEGORIES`, `subject_rows()`, `parse_subject()`. |
| `backend/app/services/chatbot.py` | Core state machine, user/state persistence, resource lookup/delivery, request logging, search, and admin commands. |
| `data/*.py` | Subject lists per branch (`cse`, `ece`, `eee`, `ice`, `me`, `civil`) across `sem1`–`sem8`; `sample.pu` is a 1-byte leftover file. |

---

## 6. Implemented Features

- **Gateway**: QR pairing, multi-file auth state, auto-reconnect on non-`loggedOut` disconnect, private-chat-only filtering, text & caption extraction, document download/upload, text & PDF document sending.
- **Student Flow**: `hi`/`hello`/`hey`/`start`/`/start`/`menu`/`home`, `help`/`/help`/`5`, `back`/`0` navigation, `1` → scheme → semester → branch → subject → category (`notes`/`pyq`/`model`/`video`/`request`), `4`/`trending` top requested subjects.
- **Admin Flow**: `WHATSAPP_ADMINS` check, `!admin`, `!stats`, `!list`, `!upload <cat> <year> <branch> <sem> <subject>` + document or video URL, `cancel`, `!delete`.
- **Legacy Migration Support**: Preserves `legacy_telegram_file_id` column in `resources` and informs students when a resource needs re-uploading.

---

## 7. Missing Features

- **Docker & Deployment Config**: No `Dockerfile`, `docker-compose.yml`, `.dockerignore`, or systemd/PM2 process configs.
- **Database Migrations**: No Alembic or versioned SQL migrations.
- **Rate Limiting & Abuse Protection**: No per-user or per-endpoint rate limiting.
- **Persistent Deduplication**: No PostgreSQL-backed `processed_messages` table.
- **Session Expiration / TTL**: `conversations.updated_at` is recorded but never checked for expiry.
- **Automated Tests**: Zero unit, integration, or end-to-end tests in the repository.
- **Consent / Opt-Out & Privacy**: No `/stop` or data deletion mechanism.

---

## 8. Broken or Incomplete Implementations

- **[CRITICAL] `search <query>` crashes with `NameError`**: `backend/app/services/chatbot.py` line 42 references `DATA.items()`, but `DATA` is never imported in `chatbot.py`.
- **[HIGH] Advertised shortcuts not implemented**: `WELCOME` promises *"You can also type a subject name or code directly"* and `HELP` promises *"notes GEC... (subject code/name search)"*, but neither works from `home`.
- **[HIGH] Numbered subject list cannot be selected by number**: `prompt_for_state` prints `1. ...`, `2. ...`, yet `step == 'subject'` matches input as a substring against `code`/`title`. Typing `6` matches the first subject containing `"6"` in its code (e.g., `GYESL106`) rather than the 6th item.
- **[HIGH] Orphaned files on `!delete`**: `!delete` removes the DB row but leaves the file in `storage/resources/`.
- **[HIGH] Hardcoded `application/pdf` MIME type on send**: `messageHandler.js` line 41 always sends `mimetype: 'application/pdf'` even though `main.py` accepts `.doc`, `.docx`, `.ppt`, `.pptx`, `.zip`.
- **[MEDIUM] `2019` scheme shows `2024` subjects**: `SCHEMES` offers `2024` and `2019`, but `data/` only contains one subject dictionary per branch.
- **[MEDIUM] `sem8` missing `|` separator**: `ece.py`, `eee.py`, `ice.py`, `me.py`, and `civil.py` have `"Comprehensive Course Viva-Voce"` without `|`.
- **[MEDIUM] `back` during `await_upload` & `semester` digit extraction**: `back` during `await_upload` silently resets to `home` without cancelling message; `re.sub(r'[^0-9]', '', raw)` concatenates multiple numbers (e.g., `"sem 3 2024"` → `"32024"`).

---

## 9. Security Vulnerabilities

| Severity | Finding | Location |
| :--- | :--- | :--- |
| **CRITICAL** | Plaintext WhatsApp credentials on disk (`auth_info_baileys/`) with no encryption at rest. | `whatsapp-gateway/src/connection.js` |
| **CRITICAL** | No rate limiting on `/internal/*` or incoming WhatsApp messages (DoS / memory exhaustion via concurrent uploads). | `main.py`, `messageHandler.js` |
| **HIGH** | Full-file buffering in memory (`await file.read(...)` and `await readFile(item.path)`) up to `MAX_UPLOAD_MB` (30 MB) per concurrent request. | `main.py`, `messageHandler.js` |
| **HIGH** | Exception swallowing in `/internal/upload` (`except Exception:` masks DB/IO errors as `403 No authorized upload is pending`) and writes file to disk *before* checking admin/state authorization. | `backend/app/api/main.py` |
| **HIGH** | Baileys `@lid` vs `@s.whatsapp.net` JID split: `remoteJid` may be a LID while `remoteJidAlt` is the phone JID, potentially splitting user state or misidentifying admins if `remoteJidAlt` is absent. | `whatsapp-gateway/src/messageHandler.js` |
| **MEDIUM** | Path coupling: `resources.storage_path` stores absolute host paths; `messageHandler.js` reads `item.path` directly without path-jail validation. | `main.py`, `chatbot.py`, `messageHandler.js` |
| **LOW** | `WHATSAPP_ADMINS` relies on spoofable gateway-supplied `admin_identity` if `INTERNAL_API_TOKEN` is ever leaked. | `main.py`, `chatbot.py` |

**Positive Security Practices Observed:**
- Constant-time token comparison (`secrets.compare_digest`).
- Parameterized SQL queries (`$1`, `$2`, ...) throughout `chatbot.py` — no SQL injection found.
- UUID-based safe filenames (`uuid.uuid4().hex + suffix`) preventing path traversal on upload.
- `.gitignore` excludes `.env`, `auth_info_baileys/`, and `storage/**`.

---

## 10. Dependency and Compatibility Audit

- **Node.js & Baileys**: `package.json` specifies `node >=20` and `@whiskeysockets/baileys ^6.7.18`. No `package-lock.json` is present. Baileys 6.7.x is compatible with Node 20+, though WhatsApp protocol changes frequently require patch updates to Baileys.
- **Python & FastAPI**: `requirements.txt` uses wide upper bounds (`fastapi>=0.115,<1`, `uvicorn[standard]>=0.30,<1`, `asyncpg>=0.29,<1`). Installing today pulls FastAPI `0.167.0`, where `@app.on_event("startup"|"shutdown")` in `main.py` is deprecated (use `lifespan`).
- **Import Path Fragility**: `catalog.py` imports `from data import DATA`. This works only when `uvicorn` is launched from the repository root with `--app-dir backend`; launching from inside `backend/` fails with `ModuleNotFoundError`.

---

## 11. Database Analysis

- **Driver**: `asyncpg` connection pool (`min_size=1`, `max_size=10`, `command_timeout=30`).
- **Tables**:
  - `platform_users` (`platform_user_id` TEXT UNIQUE, `display_name`, `created_at`, `last_seen_at`)
  - `resources` (`category`, `year`, `branch`, `semester`, `subject`, `storage_path`, `file_name`, `video_url`, `legacy_telegram_file_id`, `created_at`) + composite index `resources_lookup_idx`
  - `resource_requests` (`platform_user_id`, `category`, `year`, `branch`, `semester`, `subject`, `created_at`)
  - `conversations` (`platform_user_id` PK, `state` JSONB, `updated_at`)
- **Gaps**: No `processed_messages` table, no `storage_size_bytes` or `mime_type` columns on `resources`, no foreign keys or soft-delete/audit columns, and no migration tool.

---

## 12. WhatsApp Integration Analysis

- **Unofficial API Risk**: `@whiskeysockets/baileys` reverse-engineers WhatsApp Web. Accounts can be rate-limited or banned for automated messaging. Must use a dedicated test number and document Terms of Service risk.
- **Reconnection**: Fixed 3s `setTimeout` without exponential backoff, jitter, or cleanup of previous socket event listeners.
- **Deduplication**: `Set` cleared wholesale at 5000 entries; lost on restart.
- **Error Handling**: Backend errors are logged in `messageHandler.js` without notifying the student.

---

## 13. Student Conversation Workflow Analysis

Tested against the expected flow (`Hi` → `1` → `2024` → `Semester 2` → `ECE` → `Network Theory` → `1`):
- **Core Browse Flow**: Works end-to-end (verified with mocked DB). Note: *Network Theory* (`PCECT205`) is in `sem2` in `data/ece.py`, not `sem3`.
- **Back / Home Navigation**: `back` / `0` works across `scheme` ↔ `semester` ↔ `branch` ↔ `subject` ↔ `category`; `hi`/`hello`/`menu`/`home` resets to `home`.
- **Missing/Broken**: `search <query>` crashes (`NameError`); direct subject typing from `home` and `notes <subject>` shortcut are unimplemented; numeric subject selection (`1`–`N`) is broken.

---

## 14. Admin Workflow Analysis

- Commands (`!admin`, `!stats`, `!list`, `!upload`, `!delete`) are gated by `ADMINS` set from `WHATSAPP_ADMINS`.
- `!upload` uses a two-step state (`await_upload`) followed by a WhatsApp document or `http(s)://` URL.
- **Gaps**: `!delete` does not remove files from disk; `!list` is capped at `LIMIT 50` with no pagination; no `!requests` command to inspect `resource_requests` details.

---

## 15. Deployment Readiness

**Status: NOT READY FOR PRODUCTION.**  
Requires fixing the `search_subject` crash, adding persistent deduplication, rate limiting, `storage/` cleanup on delete, MIME type tracking, `Dockerfile`/`docker-compose.yml`, and live PostgreSQL + WhatsApp linked-device testing.

---

## 16. Testing Results

*Note: No local PostgreSQL instance or live WhatsApp linked-device session was available; DB and WhatsApp transport were mocked.*

| Check | Scope | Result |
| :--- | :--- | :--- |
| `python -m compileall -q backend data` | All Python files | **PASS** (exit 0) |
| `node --check whatsapp-gateway/src/*.js` | All 4 JS files | **PASS** (exit 0) |
| `data` catalogue inspection | All 6 branches | **PASS** (418 total subjects; 5 `sem8` entries missing `\|`) |
| Python import & FastAPI `TestClient` (mocked DB) | `/health`, `/internal/message`, `/internal/upload` | **PASS** (auth 401, `.exe` 400, no-pending-upload 403) |
| Conversation flow (mocked DB) | Browse, `back`/`0`, admin `!stats` | **PASS** for browse & `back`; **FAIL** on `search network theory` (`NameError: name 'DATA' is not defined`) and direct subject typing |
| `backendClient.js` against local mock HTTP server | `sendTextToBackend`, `uploadDocumentToBackend` | **PASS** |
| Live PostgreSQL & Live WhatsApp QR/messaging | End-to-end | **NOT TESTED** (no PostgreSQL or linked device in environment) |

---

## 17. Prioritized Improvement Recommendations

1. **[CRITICAL]** Import `DATA` in `backend/app/services/chatbot.py` (or move search into `catalog.py`) to fix `search_subject()`.
2. **[CRITICAL]** Add per-user and per-endpoint rate limiting (gateway + FastAPI) and persistent message deduplication in PostgreSQL.
3. **[HIGH]** Fix `/internal/upload` to validate admin + `await_upload` state *before* writing to disk, and stop masking DB/IO exceptions as `403`.
4. **[HIGH]** Store `mime_type` in `resources`, serve files via an authenticated backend download endpoint (or relative `STORAGE_DIR` path) instead of hardcoded `application/pdf` + host-coupled absolute paths, and delete disk files during `!delete`.
5. **[HIGH]** Fix subject numeric selection (`1`–`N`) and implement direct subject search from `home`.
6. **[MEDIUM]** Replace `@app.on_event` with FastAPI `lifespan`, add exponential backoff to `connection.js`, add session TTL, and add `Dockerfile` + `docker-compose.yml` + Alembic migrations.
7. **[LOW]** Clean up `data/sample.pu`, standardize `sem8` `|` separators, and pin dependencies with lockfiles.
