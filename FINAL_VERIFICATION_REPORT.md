# Final Verification Report — KTU Study Bot (WhatsApp Edition)

**Date:** 2026-12-12  
**Status:** Ready for user review, Git push, and Render redeployment (no auto-push or auto-deploy performed).

---

## 1. Modified & Created Files
- **Created**:
  - `whatsapp-gateway/src/authSync.js` — MongoDB-backed WhatsApp auth restore & debounced/serialized sync.
  - `FINAL_VERIFICATION_REPORT.md` — this report.
- **Modified**:
  - `backend/app/config.py` — added `STORAGE_BACKEND` (`local` default, `gridfs` supported).
  - `backend/app/database/db.py` — added `whatsapp_auth` unique index and `get_gridfs_bucket()`.
  - `backend/app/api/main.py` — added GridFS upload/streaming download, local fallback, and `GET`/`PUT`/`DELETE /internal/auth-state`.
  - `backend/app/services/chatbot.py` — added `poll_reply()` (12-option chunking), 7 native poll menus, GridFS delete support, and `_fulfill_and_build_notifications()`.
  - `whatsapp-gateway/src/authSync.js` — MongoDB-backed auth restore, debounced/serialized sync, and `clearAuthState()` for `401` recovery.
  - `whatsapp-gateway/src/connection.js` — wired `restoreAuthState()`, `authSyncManager`, `flushSync()`, `getMessage` callback, and `handleSocketClose()` single-flight `401` auto-recovery (capped at 3 consecutive recoveries).
  - `whatsapp-gateway/src/messageHandler.js` — added `sentPolls` (max 2,000), `sentNotifications` (max 2,000), poll sending with text fallback, and `resolvePollVoteValue()`.
  - `backend/tests/conftest.py`, `backend/tests/test_api_and_admin.py`, `backend/tests/test_conversation.py`, `whatsapp-gateway/test/gateway.test.js` — expanded test coverage.
  - `render.yaml`, `.env.example`, `README.md`, `RENDER_DEPLOYMENT_GUIDE.md`, `TEST_REPORT.md` — updated configuration and documentation.

---

## 2. Final Test Counts & Results (Mocked vs Real)
- **Python (`.\.venv\Scripts\python.exe -m pytest -v backend/tests`)**: **20 passed** (real FastAPI `TestClient` + `data/` catalogue; **mocked** `FakeMongoDB` and `FakeGridFSBucket`).
- **Node.js (`cd whatsapp-gateway && npm test`)**: **20 passed** (real Node.js ESM + `node:http` health server; **mocked** Baileys socket/poll/interactive crypto and `fetch`).
- **Syntax & Config**: `compileall` (exit 0), `node --check` on all 6 gateway files (exit 0), `render.yaml` YAML check (PASS), `npm ci --omit=dev --dry-run` (PASS).

---

## 3. Deployment Configuration & Required Environment Variables

### Render Backend (`ktu-study-bot-backend`)
- `DATABASE_URL` *(MongoDB Atlas `mongodb+srv://...`)*
- `MONGODB_DB_NAME=ktu_study_bot` *(or your Atlas DB name, e.g. `SIUU`)*
- `INTERNAL_API_TOKEN` *(shared Bearer secret)*
- `WHATSAPP_ADMINS` *(digits only, international format)*
- `STORAGE_BACKEND=gridfs`
- `STORAGE_DIR=./storage`
- `MAX_UPLOAD_MB=15`
- `SESSION_TTL_HOURS=24`
- `LOG_LEVEL=INFO`

### Render Gateway (`ktu-study-bot-gateway`)
- `BACKEND_URL=https://ktu-study-bot-whatsapp.onrender.com` *(HTTPS required)*
- `INTERNAL_API_TOKEN` *(exact same secret)*
- `AUTH_DIR=./auth_info_baileys`
- `WHATSAPP_PAIRING_PHONE` *(optional, digits only for pairing code)*
- `BACKEND_TIMEOUT_MS=65000`
- `LOG_LEVEL=info`

---

## 4. MongoDB Collections & Indexes
- `platform_users`: unique `platform_user_id`
- `resources`: unique `id`, lookup `(category, year, branch, semester, subject)`, partial unique `(..., file_sha256)` & `(..., video_url)`
- `resource_requests`: `(subject, status)`
- `conversations`: unique `platform_user_id`
- `processed_messages`: unique `message_id`, `created_at`
- `admin_users`: unique `phone_number`
- `audit_logs`: `created_at` desc
- `resource_categories`: seeded (`notes`, `pyq`, `model`, `video`)
- `counters`: auto-increment sequences
- `whatsapp_auth`: unique `filename`
- GridFS (`fs.files` / `fs.chunks`): managed by `AsyncGridFSBucket`

---

## 5. Security Checks
- Bearer `INTERNAL_API_TOKEN` enforced with `secrets.compare_digest` on `/internal/message`, `/internal/upload`, `/internal/files/{id}`, and `/internal/auth-state`.
- Strict flat `.json` allowlist (`AUTH_FILENAME_RE`) + `creds.json` presence check + UTF-8 JSON validation on `/internal/auth-state`.
- HTTPS enforced for remote `BACKEND_URL` in `authSync.js`.
- Poll votes only forward values present in `pollEntry.optionMap` (never arbitrary text).
- No secrets, tokens, QR codes, or auth payloads logged or exposed in `/health`.

---

## 6. Known Limitations
1. **MongoDB Atlas M0 capacity**: 512 MB total shared across collections and GridFS chunks/metadata.
2. **Legacy local-only resources**: Any resource uploaded before `STORAGE_BACKEND=gridfs` with only a `storage_path` on an ephemeral Render disk will prompt for re-upload if the container restarted.
3. **In-memory `sentPolls` & `sentNotifications`**: Cleared on gateway restart (taps on pre-restart polls are safely ignored; failed student notifications after DB `fulfilled` update are logged rather than queued in a separate outbox).
4. **Render Free 15-minute sleep**: Gateway disconnects when sleeping until woken by HTTP traffic.
5. **Live verification pending**: Live WhatsApp poll rendering/voting, GridFS survival across a Render restart, and `whatsapp_auth` auto-restore must be verified after deploying.

---

## 7. Exact Git Commands (Run When Ready)
```powershell
git status
git add .
git commit -m "Add native WhatsApp polls, GridFS storage, persistent auth sync, and student upload notifications"
git push origin main
```

---

## 8. Exact Render Redeployment Procedure
1. Push to `main` using the commands above.
2. In **Render Dashboard -> Backend Service -> Environment**, add/verify:
   - `STORAGE_BACKEND=gridfs`
   - `MAX_UPLOAD_MB=15`
3. Deploy latest commit on **Backend**, verify `https://<backend>.onrender.com/health` returns `"status":"ok"`.
4. Deploy latest commit on **Gateway** (`ktu-study-bot-gateway`), verify `/health` and logs.

---

## 9. Live Verification Checklist
- [ ] Send `Hi` -> native WhatsApp Poll menu appears; tapping `1️⃣ Get Notes / PYQs` advances to Scheme Poll.
- [ ] Navigate `Scheme -> Semester -> Branch -> Subject (including >12 subject list) -> Category`.
- [ ] Type `search network theory` and `1` (verify typed fallback still works).
- [ ] As student, request a missing resource (`notes pcect303` -> `1`).
- [ ] As admin (`!upload notes 2024 ece sem3 pcect303`), upload a PDF -> verify waiting student receives notification & can download the PDF.
- [ ] Restart `ktu-study-bot-backend` on Render -> verify student can still download the PDF from GridFS.
- [ ] Restart `ktu-study-bot-gateway` on Render -> verify WhatsApp reconnects from MongoDB `whatsapp_auth` without re-pairing.
