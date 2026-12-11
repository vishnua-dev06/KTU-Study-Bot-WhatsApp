# Final Deployment Checklist — KTU Study Bot (Render Free Tier)

**Verification Date:** 2026-12-11  
**Target Platform:** Render Free Tier (₹0/month, testing & demonstration)

---

## 1. Pre-Deployment Verification Results

| # | Check | Status | Observed Evidence |
| :--- | :--- | :--- | :--- |
| 1 | `whatsapp-gateway/package-lock.json` exists & commit-ready | **PASS** | File exists and is not excluded by `.gitignore`. Note: `.git` is not initialized in this workspace yet (`git init` needed before pushing to GitHub). |
| 2 | `package-lock.json` matches `package.json` & `npm ci --omit=dev` succeeds | **PASS** | `npm ci --omit=dev` in `whatsapp-gateway/` installed 90 packages cleanly with 0 vulnerabilities. |
| 3 | Root `requirements.txt` & FastAPI start command | **PASS** | `requirements.txt` lists `fastapi`, `uvicorn[standard]`, `asyncpg`, `python-dotenv`, `python-multipart`, `pydantic`. `render.yaml` uses `uvicorn app.api.main:app --app-dir backend --host 0.0.0.0 --port $PORT`. |
| 4 | Render Blueprint DB & service references | **PASS** | `render.yaml` defines `ktu-study-bot-db` (`plan: free`) and links `DATABASE_URL` to `ktu-study-bot-backend` via `fromDatabase`. |
| 5 | Matching `INTERNAL_API_TOKEN` configuration | **PASS** | Both `ktu-study-bot-backend` and `ktu-study-bot-gateway` declare `INTERNAL_API_TOKEN` (`sync: false` in `render.yaml`); backend enforces `secrets.compare_digest` on `Bearer` header. |
| 6 | `BACKEND_URL` configuration | **PASS** | `backendClient.js` reads `process.env.BACKEND_URL` (trailing slash stripped) with `65000ms` timeout and cold-start retry. **Where to enter:** Render Dashboard -> `ktu-study-bot-gateway` -> **Environment** -> `BACKEND_URL` = `https://<your-backend-name>.onrender.com`. |
| 7 | `PORT` handling in both services | **PASS** | Backend binds `0.0.0.0:$PORT` via `--port $PORT`; gateway `index.js` binds `0.0.0.0:${PORT:-3000}` via `startHealthServer`. |
| 8 | Both `/health` endpoints work | **PASS** | Backend `GET /health` (`200 OK`) verified via FastAPI `TestClient`; gateway `GET /health` (`200 OK`) verified via `node:http` test. |
| 9 | All Python & Node.js tests pass | **PASS** | `pytest -v backend/tests`: **14 passed** (mocked PostgreSQL). `npm test` in `whatsapp-gateway/`: **8 passed** (mocked Baileys & `fetch`). |
| 10 | `render.yaml` syntax & service definitions valid | **PASS** | Validated with `yaml.safe_load`; `databases` (`ktu-study-bot-db`) and `services` (`ktu-study-bot-backend`, `ktu-study-bot-gateway`) are well-formed. |

---

## 2. Exact Next Deployment Steps

1. **Initialize Git & Push to GitHub** (ensure `.env`, `auth_info_baileys/`, and `storage/resources/` remain untracked via `.gitignore`):
   ```powershell
   git init
   git add .
   git commit -m "Prepare KTU Study Bot WhatsApp Edition for Render"
   git remote add origin <YOUR_GITHUB_REPO_URL>
   git push -u origin main
   ```
2. **Generate a Shared Secret Locally** (do not share or commit it):
   ```powershell
   -join ((1..32) | ForEach-Object { "{0:x2}" -f (Get-Random -Maximum 256) })
   ```
3. **Create Blueprint on Render**:
   - Render Dashboard -> **New + -> Blueprint** -> select your GitHub repo.
   - Enter `INTERNAL_API_TOKEN` (same generated secret on both services) and `WHATSAPP_ADMINS` (digits only, international format, e.g. `919876543210`).
   - Temporarily set `BACKEND_URL` on `ktu-study-bot-gateway` to `https://ktu-study-bot-backend.onrender.com` (or update it right after `ktu-study-bot-backend` finishes creating and shows its exact `.onrender.com` URL).
4. **Verify Backend Health**:
   - Open `https://<your-backend-name>.onrender.com/health` and confirm `{"status":"ok","database":"connected",...}`.
5. **Update `BACKEND_URL` & Pair WhatsApp QR**:
   - Confirm `BACKEND_URL` on `ktu-study-bot-gateway` -> **Environment** matches the exact `https://<your-backend-name>.onrender.com` URL (no trailing slash). Save/redeploy if changed.
   - Open `ktu-study-bot-gateway` -> **Logs** -> scan the QR code from your dedicated test phone (**WhatsApp -> Settings -> Linked Devices -> Link a Device**).
6. **Run Live Smoke Test**:
   - Send `Hi` from a student WhatsApp account -> navigate `1 -> 2024 -> Semester 3 -> ECE -> 3 -> 1`.
   - Send `!admin` and `!stats` from the `WHATSAPP_ADMINS` WhatsApp account.
