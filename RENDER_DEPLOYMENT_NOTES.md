# Render Free Deployment Notes & Architectural Trade-offs

## 1. Why Both Services Run as Render Web Services
Render Free Tier does **not** include free Background Workers. Every free service must bind an HTTP server to `0.0.0.0:$PORT` and respond to health checks:
- **FastAPI Backend**: Bound via `uvicorn app.api.main:app --app-dir backend --host 0.0.0.0 --port $PORT`, exposing `/health`.
- **Baileys Gateway**: Runs a lightweight built-in `node:http` server ([healthServer.js](whatsapp-gateway/src/healthServer.js)) on `0.0.0.0:$PORT`, exposing `/` and `/health` alongside the Baileys WebSocket client.

---

## 2. Ephemeral Filesystem & Baileys Session Persistence
Render Free Web Services do **not** support Persistent Disks. Every redeploy, restart, or sleep/wake cycle can reset the container filesystem:
- **`auth_info_baileys/`**: When wiped, the WhatsApp linked-device session is lost and the owner must re-scan the QR code in the Render gateway logs.
- **`storage/resources/`**: Uploaded PDFs/documents stored on local disk are temporary on Render Free and will be lost on container restart. Database rows in `resources` remain, and the bot will gracefully inform students if a file is missing on disk and log a re-upload request.

### Free-Compatible External Object Storage Proposal (Future Enhancement)
To persist uploaded PDFs across Render restarts at ₹0/month without breaking the existing `resources` table:
1. Use **Cloudflare R2** (10 GB/month free, zero egress fees) or **Supabase Storage** (1 GB free).
2. Store the object key in `resources.storage_path` (e.g., `r2://resources/<uuid>.pdf`) alongside `file_name`, `mime_type`, and `file_sha256`.
3. In `POST /internal/upload` and `GET /internal/files/{resource_id}`, upload/stream via S3-compatible `boto3` (or `httpx` signed requests) when `STORAGE_BACKEND=s3`, while keeping local disk `STORAGE_DIR` as the default for VPS/Docker.

---

## 3. Cold Starts, Sleep Behavior & Timeouts
- **15-minute inactivity sleep**: On Render Free, if either service receives no HTTP traffic for 15 minutes, it spins down. While `ktu-study-bot-gateway` is asleep, its Baileys WebSocket is closed and incoming WhatsApp messages are **not** processed until the gateway is woken up.
- **Cold-start handling**: When the gateway is awake and the backend is asleep, the first message can take 30–60 seconds while FastAPI boots and runs `run_migrations()`. [backendClient.js](whatsapp-gateway/src/backendClient.js) uses a `65000ms` default timeout (`BACKEND_TIMEOUT_MS`) and automatically retries once on `502`/`503`/`504` or connection timeout.

---

## 4. Database Migrations & Connection Limits
- **Safe single-execution migrations**: [db.py](backend/app/database/db.py) acquires PostgreSQL advisory lock `pg_advisory_lock(84729103)` before checking `schema_migrations` and applying SQL files, preventing race conditions during overlapping deploys.
- **Connection pooling**: `asyncpg.create_pool` is configured with `min_size=1, max_size=5` to stay well within Render Free PostgreSQL connection limits.
- **Render PostgreSQL retention**: Render Free PostgreSQL instances are intended for testing/demos and expire after their free-tier window; back up data with `pg_dump` if needed.

---

## 5. Security Notes for Public-URL Communication
Because Render Free services communicate over public `https://*.onrender.com` URLs rather than a private Docker bridge network:
- Always set a long random `INTERNAL_API_TOKEN` in both services.
- Never commit `.env` or `auth_info_baileys/`.
- Never expose QR codes, `INTERNAL_API_TOKEN`, or `DATABASE_URL` in `/health` or logs.
- Existing [docker-compose.yml](docker-compose.yml), [backend/Dockerfile](backend/Dockerfile), and [whatsapp-gateway/Dockerfile](whatsapp-gateway/Dockerfile) remain intact for future Linux VPS deployment.
