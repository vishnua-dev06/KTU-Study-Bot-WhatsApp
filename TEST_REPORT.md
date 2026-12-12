# Test Report — KTU Study Bot (WhatsApp Edition)

**Test Date:** 2026-12-12  
**Environment:** Windows 11, Python 3.12.10 (`.venv`), Node.js v26.13.0

---

## 1. Automated Test Summary (Actual Execution Results)

| Suite | Command | Total | Passed | Failed | Skipped | Real vs Mocked |
| :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| Python syntax | `.\.venv\Scripts\python.exe -m compileall -q backend data` | — | Pass | 0 | 0 | Real |
| Node.js syntax | `node --check whatsapp-gateway/src/*.js` | 6 files | 6 | 0 | 0 | Real |
| `render.yaml` check | `yaml.safe_load(open('render.yaml'))` | 1 | 1 | 0 | 0 | Real |
| Lockfile check | `npm ci --omit=dev --dry-run` | 1 | 1 | 0 | 0 | Real |
| Python `pytest` | `.\.venv\Scripts\python.exe -m pytest -v backend/tests` | **20** | **20** | **0** | **0** | Real FastAPI `TestClient` + real `data/` + **Mocked MongoDB (`FakeMongoDB` & `FakeGridFSBucket`)** |
| Node.js `node --test` | `cd whatsapp-gateway && npm test` | **20** | **20** | **0** | **0** | Real Node.js ESM + `node:http` + **Mocked Baileys & `fetch`** |

---

## 2. Test Coverage Breakdown

### Python (`backend/tests/` — 20 tests)
- **`test_catalog.py` (5 tests)**: All 6 branches populated (418 subjects), `parse_subject` with/without `|`, `search_subject`, and `match_subject_in_list` by number, code, and name.
- **`test_conversation.py` (5 tests)**: Full student navigation with interactive payloads & typed fallback, `back`/`help`/`menu`/invalid inputs, `search`/`notes` shortcuts, >12 subject lists (`ece sem4`), duplicate `message_id` suppression, and session TTL expiration.
- **`test_api_and_admin.py` (9 tests)**: `/health` (`ok` and `degraded` on DB failure), Bearer auth (`401`), rate limiting, non-admin command blocking, upload auth *before* disk write, local DOCX upload/download/delete, GridFS upload/chunked streaming/duplicate cleanup/delete/404, `/internal/auth-state` `GET`/`PUT`/`DELETE` & path-traversal validation, `!broadcast` confirmation, and waiting-student notifications for document & video uploads.
- **`test_migrations.py` (1 test)**: `ensure_indexes_and_seed()` creates indexes and seeds categories/admins.

### Node.js (`whatsapp-gateway/test/gateway.test.js` — 20 tests)
- Private-chat filtering (`@g.us`, `@broadcast`, `fromMe`), message & interactive reply ID extraction, local dedup & rate limiting, `sendResponses` text/document/notifications/retry-dedup, `backendClient` auth & `503` cold-start retry, `healthServer` `/health` & `/status`, `sentPolls` 2,000-entry bound & `decryptPollVote` mapping, `buildInteractiveButtons` (`quick_reply` vs `single_select`), `sendInteractiveMessage` relay & text fallback, `authSync` restore/push/debounce/retry/HTTPS enforcement, `clearAuthState()`, and `handleSocketClose()` `401` recovery & loop cap.

---

## 3. Environment Limitations & Unverified Live Integrations
- Mocked tests do **not** prove live WhatsApp Web protocol compatibility or live MongoDB Atlas behavior.
- **Unverified in this local run**:
  - Live `NativeFlowMessage` (`quick_reply` / `single_select`) rendering across all WhatsApp Android/iOS client versions.
  - Live MongoDB Atlas GridFS upload/stream/delete across a Render container restart.
  - Live `401` automatic session cleanup and re-pairing on Render.
