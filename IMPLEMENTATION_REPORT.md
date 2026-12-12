# Implementation Report — KTU Study Bot (WhatsApp Edition)

> [!NOTE]
> **Historical Milestone Report:** This report documents the initial stabilization milestone (when PostgreSQL/`asyncpg` was used). The project now uses **MongoDB (`pymongo`)**, **MongoDB GridFS**, **interactive WhatsApp buttons/lists**, and **persistent `whatsapp_auth` sync**. See [ARCHITECTURE.md](ARCHITECTURE.md) and [FINAL_OPEN_SOURCE_READINESS_REPORT.md](FINAL_OPEN_SOURCE_READINESS_REPORT.md) for current details.

**Date:** 2026-12-11  
**Status:** Implementation Complete (verified via automated mocked unit/API tests; live PostgreSQL & live WhatsApp QR pairing require target environment credentials).

---

## 1. Summary of Changes by Phase

### Phase 1: Backend Stabilization & Database Migrations
- **`backend/app/config.py`**: Added `ROOT` to `sys.path` so `data/` imports succeed regardless of working directory; normalized `WHATSAPP_ADMINS` to digits-only; added `SESSION_TTL_HOURS`, `RATE_LIMIT_MAX_REQUESTS`, `RATE_LIMIT_WINDOW_SECONDS`, and `LOG_LEVEL`.
- **`backend/app/database/migrations/001_initial_schema.sql`**: Added versioned PostgreSQL schema covering `platform_users`, `resource_categories`, `resources` (with `mime_type`, `file_size`, `file_sha256`, `uploaded_by`, and unique indexes preventing duplicate files/videos), `resource_requests` (with `status`), `conversations`, `processed_messages`, `admin_users`, and `audit_logs`.
- **`backend/app/database/db.py`**: Added idempotent `run_migrations()` with `schema_migrations` tracking and automatic seeding of `WHATSAPP_ADMINS` into `admin_users`.
- **`backend/app/api/main.py`**: Replaced deprecated `@app.on_event` hooks with FastAPI `lifespan` context manager; added structured logging and enhanced `/health` to report database connectivity.

### Phase 2: WhatsApp Gateway Completion
- **`whatsapp-gateway/src/connection.js`**: Added exponential backoff with jitter (`computeBackoffMs`), stale socket listener cleanup before reconnect, configurable `AUTH_DIR`, and `getConnectionStatus()`.
- **`whatsapp-gateway/src/backendClient.js`**: Added `fetchResourceFile(resourceId)` to stream documents over authenticated `GET /internal/files/{resource_id}` instead of requiring a shared local filesystem.
- **`whatsapp-gateway/src/messageHandler.js`**: Extracted `isPrivateUserMessage`, `extractMessageDetails`, `isDuplicateLocal` (bounded LRU-style Map), and `allowRate` (per-JID sliding window); added `item.mime_type` forwarding, admin/broadcast `notifications` dispatch, and friendly user error fallback.

### Phase 3: Conversational Navigation & Subject Search
- **`backend/app/core/catalog.py`**: Fixed `parse_subject()` for `sem8` entries without `|`; implemented deterministic `search_subject()` (exact code -> prefix -> substring -> multi-token) and `match_subject_in_list()` (numbered selection, code, name, tokens).
- **`backend/app/services/chatbot.py`**: Fixed the `DATA` `NameError` in subject search; implemented numbered subject selection, `search_select` state, `notes/pyq/model/video <query>` shortcuts, direct subject search from `home`, `SESSION_TTL_HOURS` timeout handling, and PostgreSQL-backed `processed_messages` deduplication.

### Phase 4: Resource Upload, Retrieval & Delivery
- **`backend/app/api/main.py` & `chatbot.py`**: Moved admin & `await_upload` validation (`verify_upload_pending`) **before** writing any bytes to disk; added SHA-256 deduplication (`UniqueViolationError` -> friendly reply), accurate HTTP status codes (`401`, `403`, `400`, `413`, `404`, `500`), MIME type resolution for `.pdf`, `.doc`, `.docx`, `.ppt`, `.pptx`, `.zip`, and `GET /internal/files/{resource_id}` with `STORAGE_DIR` path-jail validation.

### Phase 5: Administration & Security
- **`backend/app/services/chatbot.py`**: Added `!requests`, `!list [branch]`, `!delete id <id>`, disk file unlinking on `!delete`, `!broadcast <msg>` with `CONFIRM` step, `!addadmin` / `!removeadmin`, admin notifications on missing-resource requests, and `audit_logs` recording.
- **`backend/app/services/rate_limiter.py`**: Added thread-safe sliding-window rate limiter for `/internal/message`.

### Phase 6 & 7: Automated Tests & Production Deployment
- Added `backend/tests/` (13 `pytest` tests) and `whatsapp-gateway/test/gateway.test.js` (6 `node:test` tests).
- Added `backend/Dockerfile`, `whatsapp-gateway/Dockerfile`, `.dockerignore`, `docker-compose.yml`, `DEPLOYMENT_GUIDE.md`, and `TEST_REPORT.md`.

---

## 2. Files Created or Modified
- **Modified**: `backend/app/config.py`, `backend/app/api/main.py`, `backend/app/core/catalog.py`, `backend/app/database/db.py`, `backend/app/services/chatbot.py`, `whatsapp-gateway/src/index.js`, `whatsapp-gateway/src/connection.js`, `whatsapp-gateway/src/messageHandler.js`, `whatsapp-gateway/src/backendClient.js`, `whatsapp-gateway/package.json`, `.env.example`, `whatsapp-gateway/.env.example`, `README.md`.
- **Created**: `backend/app/database/migrations/001_initial_schema.sql`, `backend/app/services/rate_limiter.py`, `backend/tests/conftest.py`, `backend/tests/test_catalog.py`, `backend/tests/test_conversation.py`, `backend/tests/test_api_and_admin.py`, `whatsapp-gateway/test/gateway.test.js`, `backend/Dockerfile`, `whatsapp-gateway/Dockerfile`, `.dockerignore`, `docker-compose.yml`, `IMPLEMENTATION_REPORT.md`, `TEST_REPORT.md`, `DEPLOYMENT_GUIDE.md`.

---

## 3. Unverified External Integrations
- **Live PostgreSQL**: Not available in the local test environment; schema SQL and `asyncpg` queries were verified against `FakePool` in `pytest` and require a live PostgreSQL run during deployment.
- **Live WhatsApp Linked-Device Pairing**: Not executed in this environment; Baileys QR pairing and live message round-trips must be verified on the target host with a dedicated test WhatsApp number.
