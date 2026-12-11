# Test Report — KTU Study Bot (WhatsApp Edition)

**Test Date:** 2026-12-11  
**Environment:** Windows 11, Python 3.12.10 (`.venv`), Node.js v26.13.0

---

## 1. Automated Test Summary

| Suite | Command | Scope | Result | Real vs Mocked |
| :--- | :--- | :--- | :--- | :--- |
| Python syntax | `python -m compileall -q backend data` | All `.py` files | **PASS** (exit 0) | Real |
| Node.js syntax | `node --check whatsapp-gateway/src/*.js` | All `.js` gateway files | **PASS** (exit 0) | Real |
| Python unit & API | `.\.venv\Scripts\python.exe -m pytest -v backend/tests` | 13 tests (catalog, conversation, FastAPI, upload/download, admin, broadcast) | **13 PASSED** | Real FastAPI/TestClient + Real `data/` + **Mocked PostgreSQL (`FakePool`)** |
| Node.js gateway | `cd whatsapp-gateway && npm test` | 6 tests (JID filtering, parsing, dedup, rate limit, response dispatch, backendClient, backoff) | **6 PASSED** | Real Node.js ESM + **Mocked Baileys socket & `fetch`** |

---

## 2. Test Coverage Breakdown

### Python (`backend/tests/`)
1. `test_catalog.py` (5 tests):
   - All 6 branches have populated subjects.
   - `parse_subject` handles both `|`-delimited and plain `sem8` titles.
   - `search_subject` finds `PCECT205 | Network Theory`, handles empty/unknown queries.
   - `match_subject_in_list` matches by list number, subject code, and subject title.
2. `test_conversation.py` (4 tests):
   - Full `Hi -> 1 -> 2024 -> Semester 3 -> ECE -> 3 -> 1` flow, missing-resource logging, and admin notification generation.
   - `back`, `help`, `menu`, and invalid scheme handling.
   - `search network theory` + numbered selection, and `notes <subject>` shortcut (multi-match and single-match).
   - `processed_messages` duplicate suppression and `SESSION_TTL_HOURS` session timeout expiration.
3. `test_api_and_admin.py` (4 tests):
   - `/health` and Bearer token `401` enforcement.
   - `/internal/upload` rejects unauthorized senders (`403`) *before* writing any file to disk.
   - Full admin `!upload` (`.docx` MIME detection, `400` on `.exe`) -> student delivery -> `GET /internal/files/{id}` -> `!delete` removing both DB row and disk file.
   - `!broadcast` confirmation flow (`CONFIRM`) and notification generation.

### Node.js (`whatsapp-gateway/test/gateway.test.js`)
1. `isPrivateUserMessage` filters `@g.us`, `@broadcast`, `status@broadcast`, and `fromMe`.
2. `extractMessageDetails` extracts text, captions, `remoteJidAlt` admin identity, and document metadata.
3. `isDuplicateLocal` and `allowRate` enforce local dedup and 25-msg/min rate limit.
4. `sendResponses` delivers text, streams documents via `fetchResourceFile` with `mime_type`, and dispatches `notifications`.
5. `sendTextToBackend` sends `Bearer` authorization header and parses JSON.
6. `computeBackoffMs` grows exponentially and caps at 30s + jitter.

---

## 3. Not Tested (External Services Unavailable)
- **Live PostgreSQL**: `001_initial_schema.sql` has not been executed against a live PostgreSQL server in this environment.
- **Live WhatsApp Web / Baileys Pairing**: No live QR scan or real WhatsApp message send/receive was performed.
