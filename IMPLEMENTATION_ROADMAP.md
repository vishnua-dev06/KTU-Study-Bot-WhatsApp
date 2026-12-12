# KTU Study Bot (WhatsApp-Only) — Implementation Roadmap (Historical)

> [!NOTE]
> **Status:** All four phases below have been implemented, and the database layer was subsequently migrated from PostgreSQL to **MongoDB** (`pymongo` `AsyncMongoClient` + GridFS). See [CHANGELOG.md](CHANGELOG.md) and [FINAL_OPEN_SOURCE_READINESS_REPORT.md](FINAL_OPEN_SOURCE_READINESS_REPORT.md) for the current state.

This roadmap sequences the fixes and enhancements required to take the audited codebase from a prototype foundation to a stable, secure, maintainable production system.

---

## Phase 1: Critical Bug Fixes (Immediate)
1. **Fix `search_subject()` `NameError`**: Import `DATA` in `backend/app/services/chatbot.py` (or move `search_subject()` into `backend/app/core/catalog.py`) so `search <query>` works.
2. **Fix `/internal/upload` authorization order & error handling**: Validate admin identity and `await_upload` state *before* writing uploaded bytes to disk; stop masking DB/IO errors as `HTTP 403`.
3. **Fix subject selection by number**: Allow students to reply with either the list number (`1`, `2`, ...) or subject code/name in `step == 'subject'` without accidental substring collisions.
4. **Fix `data/` import path**: Ensure `backend/` resolves `data/` reliably regardless of working directory, and standardize `sem8` `|` separators across `ece.py`, `eee.py`, `ice.py`, `me.py`, `civil.py`; remove stray `data/sample.pu`.

## Phase 2: Student & Admin UX Completeness
1. **Implement advertised shortcuts**: Support direct subject code/name search from `home` and `notes <subject>` prefix as documented in `WELCOME` and `HELP`.
2. **Fix MIME type delivery**: Store `mime_type` in `resources` and pass it to `messageHandler.js` instead of hardcoding `application/pdf`.
3. **Clean up disk files on `!delete`**: Delete the file at `storage_path` when an admin runs `!delete`, and handle missing files gracefully.
4. **Improve `semester` parsing & `back` from `await_upload`**: Parse semester numbers cleanly (e.g., first valid `1–8` token) and print a clear cancellation message on `back` during upload.
5. **Session expiration**: Expire stale `conversations` states after a configurable TTL (e.g., 24 hours) and reset cleanly to `home`.

## Phase 3: Security, Reliability & Persistence
1. **Persistent Message Deduplication**: Add a `processed_messages (message_id PK, created_at)` table in PostgreSQL (with periodic cleanup) to replace the volatile in-memory `seen` Set.
2. **Rate Limiting**: Add per-JID sliding-window rate limiting in `whatsapp-gateway` and request throttling in FastAPI.
3. **Decouple Storage from Shared Filesystem**: Serve files via an authenticated `GET /internal/files/{resource_id}` streaming endpoint (or relative `STORAGE_DIR` paths with path-jail checks) so gateway and backend can run in separate containers.
4. **Harden Baileys Connection & JID Handling**: Add exponential backoff with jitter on reconnect, clean up stale socket listeners, normalize `@lid` vs `@s.whatsapp.net` JIDs consistently, and send a friendly fallback message to students when the backend returns 5xx/timeout.
5. **Modernize FastAPI Lifespan**: Replace deprecated `@app.on_event("startup"|"shutdown")` with `lifespan` context manager.

## Phase 4: Testing, Migrations & Deployment
1. **Database Migrations**: Introduce Alembic (or versioned SQL migrations) instead of inline DDL in `db.py`.
2. **Automated Test Suite**: Add `pytest` unit/integration tests for `chatbot.py`, `catalog.py`, and FastAPI endpoints, plus `node --test` tests for `messageHandler.js` and `backendClient.js`.
3. **Containerization**: Add `Dockerfile`s for `backend` and `whatsapp-gateway`, `.dockerignore`, and `docker-compose.yml` with PostgreSQL and persistent volumes for `auth_info_baileys/` and `storage/`.
4. **Live Staging Verification**: Run end-to-end verification against a real PostgreSQL instance and a dedicated test WhatsApp number before production rollout.
