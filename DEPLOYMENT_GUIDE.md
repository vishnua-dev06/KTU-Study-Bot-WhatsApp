# Multi-Platform Deployment Guide — KTU Study Bot (WhatsApp Edition)

KTU Study Bot consists of two stateless-friendly services (**Python FastAPI Backend** and **Node.js Baileys Gateway**) backed by **MongoDB** (and **MongoDB GridFS** on ephemeral PaaS platforms). Both services bind `0.0.0.0:$PORT` and expose `GET /health`.

> **Important:** Only **Render** has been tested in a live environment by the maintainer so far. Configurations for **Docker/VPS, Railway, Koyeb, Heroku, and Fly.io** are provided using standard Dockerfiles/`Procfile`s/`railway.toml` and require live verification on your target platform.

---

## Platform Comparison

| Platform | Storage Mode | Config Files | Ephemeral Disk? | Notes |
| :--- | :--- | :--- | :---: | :--- |
| **Linux VPS / Docker** | `STORAGE_BACKEND=local` | `docker-compose.yml`, `Dockerfile`s | No | Persistent volumes for MongoDB, files, and auth |
| **Render (Free)** | `STORAGE_BACKEND=gridfs` | `render.yaml`, `RENDER_DEPLOYMENT_GUIDE.md` | Yes | Sleeps after 15m inactivity; uses MongoDB Atlas M0 |
| **Railway** | `STORAGE_BACKEND=gridfs` | `railway.toml`, `whatsapp-gateway/railway.toml` | Yes | Deploy 2 services from same repo (Backend at `/`, Gateway at `whatsapp-gateway/`) |
| **Koyeb** | `STORAGE_BACKEND=gridfs` | `backend/Dockerfile`, `whatsapp-gateway/Dockerfile` | Yes | Deploy 2 Docker services; set `PORT=8000` (backend) / `3000` (gateway) |
| **Heroku** | `STORAGE_BACKEND=gridfs` | `Procfile`, `whatsapp-gateway/Procfile` | Yes | Deploy 2 apps (Python buildpack at `/`, Node.js buildpack at `whatsapp-gateway/`) |
| **Fly.io** | `STORAGE_BACKEND=gridfs` (or Volumes) | `backend/Dockerfile`, `whatsapp-gateway/Dockerfile` | Optional | Two Fly apps sharing MongoDB Atlas + `INTERNAL_API_TOKEN` |

---

## 1. Docker Compose (Linux VPS — Recommended for 24/7)

```bash
cp .env.example .env
# Edit .env: set INTERNAL_API_TOKEN, WHATSAPP_ADMINS, and STORAGE_BACKEND=local
docker compose up -d --build
docker compose logs -f whatsapp-gateway
```
- FastAPI is bound to `127.0.0.1:8000` (never exposed publicly).
- Verify backend health: `curl -s http://127.0.0.1:8000/health`

---

## 2. Bare-Metal Linux VPS (`systemd`)

1. Install Python 3.11+, Node.js 20+, and MongoDB 7+ (or MongoDB Atlas).
2. Configure `.env` and `whatsapp-gateway/.env`.
3. Install dependencies:
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   cd whatsapp-gateway && npm ci --omit=dev && cd ..
   ```
4. Example `systemd` service for **Backend** (`/etc/systemd/system/ktu-backend.service`):
   ```ini
   [Unit]
   Description=KTU Study Bot FastAPI Backend
   After=network.target

   [Service]
   WorkingDirectory=/opt/KTU-Study-Bot-WhatsApp
   EnvironmentFile=/opt/KTU-Study-Bot-WhatsApp/.env
   ExecStart=/opt/KTU-Study-Bot-WhatsApp/.venv/bin/uvicorn app.api.main:app --app-dir backend --host 127.0.0.1 --port 8000
   Restart=always

   [Install]
   WantedBy=multi-user.target
   ```
5. Example `systemd` service for **Gateway** (`/etc/systemd/system/ktu-gateway.service`):
   ```ini
   [Unit]
   Description=KTU Study Bot WhatsApp Gateway
   After=network.target ktu-backend.service

   [Service]
   WorkingDirectory=/opt/KTU-Study-Bot-WhatsApp/whatsapp-gateway
   EnvironmentFile=/opt/KTU-Study-Bot-WhatsApp/whatsapp-gateway/.env
   ExecStart=/usr/bin/node src/index.js
   Restart=always

   [Install]
   WantedBy=multi-user.target
   ```

---

## 3. Render (Free Tier)
See [RENDER_DEPLOYMENT_GUIDE.md](RENDER_DEPLOYMENT_GUIDE.md) and [render.yaml](render.yaml).

---

## 4. Railway
1. Create a Railway project and connect your GitHub repo.
2. **Service 1 (Backend)**:
   - Root Directory: `/` (uses [railway.toml](railway.toml) -> `backend/Dockerfile`)
   - Env vars: `DATABASE_URL` (MongoDB Atlas), `MONGODB_DB_NAME=ktu_study_bot`, `INTERNAL_API_TOKEN`, `WHATSAPP_ADMINS`, `STORAGE_BACKEND=gridfs`, `MAX_UPLOAD_MB=15`.
3. **Service 2 (Gateway)**:
   - Root Directory: `whatsapp-gateway` (uses [whatsapp-gateway/railway.toml](whatsapp-gateway/railway.toml) -> `Dockerfile`)
   - Env vars: `BACKEND_URL=https://<backend-railway-domain>` (or Railway private URL), `INTERNAL_API_TOKEN` (same secret), `WHATSAPP_PAIRING_PHONE` (optional).

---

## 5. Koyeb
1. Create **App 1 (Backend)** from GitHub:
   - Builder: **Dockerfile** -> `backend/Dockerfile`
   - Port: `8000`, Health check: `/health`
   - Env vars: `DATABASE_URL`, `MONGODB_DB_NAME`, `INTERNAL_API_TOKEN`, `WHATSAPP_ADMINS`, `STORAGE_BACKEND=gridfs`, `MAX_UPLOAD_MB=15`.
2. Create **App 2 (Gateway)** from GitHub:
   - Work directory: `whatsapp-gateway`, Builder: **Dockerfile** -> `whatsapp-gateway/Dockerfile`
   - Port: `3000`, Health check: `/health`
   - Env vars: `BACKEND_URL=https://<backend-koyeb-url>`, `INTERNAL_API_TOKEN` (same secret), `WHATSAPP_PAIRING_PHONE` (optional).

---

## 6. Heroku
1. **Backend App** (uses root [Procfile](Procfile) and `requirements.txt`):
   - `heroku create ktu-study-bot-backend`
   - `heroku config:set DATABASE_URL="..." INTERNAL_API_TOKEN="..." WHATSAPP_ADMINS="..." STORAGE_BACKEND=gridfs MAX_UPLOAD_MB=15`
   - `git push heroku main`
2. **Gateway App** (uses [whatsapp-gateway/Procfile](whatsapp-gateway/Procfile)):
   - Deploy `whatsapp-gateway/` subdirectory (e.g., via `git subtree push --prefix whatsapp-gateway heroku-gateway main`) with `BACKEND_URL=https://ktu-study-bot-backend.herokuapp.com` and the same `INTERNAL_API_TOKEN`.

---

## 7. Fly.io
1. Deploy Backend with `fly launch --dockerfile backend/Dockerfile` (`internal_port = 8000`, `/health` check) and `fly secrets set DATABASE_URL=... INTERNAL_API_TOKEN=... STORAGE_BACKEND=gridfs`.
2. Deploy Gateway from `whatsapp-gateway/` with `fly launch --dockerfile Dockerfile` (`internal_port = 3000`, `/health` check) and `fly secrets set BACKEND_URL=https://<backend>.fly.dev INTERNAL_API_TOKEN=...`.

---

## Backup, Recovery & Secret Rotation
- **MongoDB Backup**: `mongodump --uri="<DATABASE_URL>" --archive=backup.archive`
- **Rotate `INTERNAL_API_TOKEN`**: Generate a new 32-byte hex token, update it in both services, and restart both.
