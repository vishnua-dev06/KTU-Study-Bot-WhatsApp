# Render Free Deployment Notes & Architectural Trade-offs

## 1. Why Both Services Run as Render Web Services
Render Free Tier does **not** include free Background Workers. Every free service must bind an HTTP server to `0.0.0.0:$PORT` and respond to health checks:
- **FastAPI Backend**: Bound via `uvicorn app.api.main:app --app-dir backend --host 0.0.0.0 --port $PORT`, exposing `/health`.
- **Baileys Gateway**: Runs a lightweight built-in `node:http` server (`whatsapp-gateway/src/healthServer.js`) on `0.0.0.0:$PORT`, exposing `/`, `/health`, and `/status` alongside the Baileys WebSocket client.

---

## 2. Ephemeral Filesystem & Persistence Strategy
Render Free Web Services do **not** support Persistent Disks. Container restarts or sleep/wake cycles wipe the local filesystem:
- **WhatsApp Session (`whatsapp_auth`)**: `authSync.js` restores `creds.json` and key files from MongoDB (`GET /internal/auth-state`) before starting Baileys and debounce-syncs changes (`PUT /internal/auth-state`). On `401` (`DisconnectReason.loggedOut`), `clearAuthState()` clears both local `AUTH_DIR` and MongoDB `whatsapp_auth` (`DELETE /internal/auth-state`) before requesting a fresh pairing.
- **Resource Files (`STORAGE_BACKEND=gridfs`)**: Uploaded documents are stored in **MongoDB GridFS** (`fs.files` + `fs.chunks`) rather than ephemeral local disk, with `MAX_UPLOAD_MB=15` recommended to fit comfortably within **MongoDB Atlas M0's 512 MB total free-tier cap**.

---

## 3. Cold Starts, Sleep Behavior & Timeouts
- **15-minute inactivity sleep**: On Render Free, if a service receives no HTTP traffic for 15 minutes, it spins down. While `ktu-study-bot-gateway` is asleep, its Baileys WebSocket is closed and incoming WhatsApp messages are not processed until woken.
- **Cold-start handling**: When the gateway wakes or forwards to a sleeping backend, `backendClient.js` uses a `65000ms` default timeout (`BACKEND_TIMEOUT_MS`) and automatically retries once on `502`/`503`/`504` or connection timeouts.

---

## 4. Security Notes for Public-URL Communication
Because Render Free services communicate over public `https://*.onrender.com` URLs rather than a private Docker bridge network:
- `authSync.js` enforces `https://` for all non-local `BACKEND_URL`s.
- Always set a strong random `INTERNAL_API_TOKEN` in both services and rotate it if exposed.
- Never commit `.env` or `auth_info_baileys/`, and never expose QR codes, `INTERNAL_API_TOKEN`, or `DATABASE_URL` in `/health` or logs.
- Existing `docker-compose.yml`, `backend/Dockerfile`, and `whatsapp-gateway/Dockerfile` remain intact with `STORAGE_BACKEND=local` for self-hosted VPS deployment.
