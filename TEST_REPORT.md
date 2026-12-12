# Test Report — KTU Study Bot (WhatsApp Edition)

**Test Date:** 2026-12-12  
**Environment:** Windows 11, Python 3.12.10 (`.venv`), Node.js v26.13.0

---

## 1. Automated Test Summary

| Suite | Command | Scope | Result | Real vs Mocked |
| :--- | :--- | :--- | :--- | :--- |
| Python syntax | `.\.venv\Scripts\python.exe -m compileall -q backend data` | All `.py` files | **PASS** (exit 0) | Real |
| Node.js syntax | `node --check whatsapp-gateway/src/*.js` | All `.js` gateway files | **PASS** (exit 0) | Real |
| `render.yaml` validation | `yaml.safe_load(open('render.yaml'))` | Blueprint structure & envVars | **PASS** | Real |
| Lockfile consistency | `npm ci --omit=dev --dry-run` | `package.json` vs `package-lock.json` | **PASS** | Real |
| Python unit & API | `.\.venv\Scripts\python.exe -m pytest -v backend/tests` | 18 tests (catalog, polls, chunking, GridFS, local fallback, `/internal/auth-state`, waiting-student alerts, admin) | **18 PASSED** | Real FastAPI/TestClient + Real `data/` + **Mocked MongoDB (`FakeMongoDB` & `FakeGridFSBucket`)** |
| Node.js gateway | `cd whatsapp-gateway && npm test` | 15 tests (JID filtering, polls, 2000-entry cache, vote decryption, authSync restore/push/debounce/retry, notifications, healthServer) | **15 PASSED** | Real Node.js ESM + `node:http` + **Mocked Baileys & `fetch`** |

---

## 2. Clearly Distinguished Unverified Live Integrations
- **Live MongoDB Atlas GridFS**: Verified with `FakeGridFSBucket`; live Atlas M0 GridFS upload/stream/delete after a Render restart has not been run yet.
- **Live WhatsApp Polls & Auth Sync**: Verified with mocked Baileys `decryptPollVote` / `getAggregateVotesInPollMessage` and mocked `fetch`; live WhatsApp poll rendering/voting and post-restart session restore require testing on the live Render deployment.
