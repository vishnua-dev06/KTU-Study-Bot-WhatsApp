# Render Free Deployment Guide — KTU Study Bot (WhatsApp Edition)

This guide explains how to deploy **KTU Study Bot (WhatsApp-only)** on **Render Free Tier (₹0/month)** with **MongoDB Atlas M0**, without Docker Desktop.

> **Important Free-Tier Expectations:**  
> Render Free Web Services sleep after **15 minutes of inactivity** and have an **ephemeral filesystem**. With **MongoDB GridFS (`STORAGE_BACKEND=gridfs`)** and **MongoDB Auth Sync (`whatsapp_auth`)**, uploaded files and WhatsApp pairing survive container restarts, but **MongoDB Atlas M0 free tier is capped at 512 MB total storage** (including GridFS chunks and metadata).

---

## Step 1: Prepare MongoDB Atlas (Free M0 — 512 MB)
1. Create a free **M0 Cluster** on [MongoDB Atlas](https://www.mongodb.com/atlas).
2. In **Network Access**, allow `0.0.0.0/0` (required for Render's dynamic outbound IPs).
3. In **Database Access**, create a database user with an **alphanumeric** password.
4. Copy the **Drivers (Python)** connection string (`mongodb+srv://...`).

---

## Step 2: Configure FastAPI Backend Web Service (Free)
1. Render Dashboard -> **New + -> Web Service** -> connect your GitHub repo.
2. Settings:
   - **Runtime**: `Python 3` | **Plan**: `Free`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn app.api.main:app --app-dir backend --host 0.0.0.0 --port $PORT`
   - **Health Check Path**: `/health`
3. Environment Variables:
   - `PYTHON_VERSION` = `3.12.10`
   - `DATABASE_URL` = *(your `mongodb+srv://...` URI)*
   - `MONGODB_DB_NAME` = `ktu_study_bot`
   - `INTERNAL_API_TOKEN` = *(generate 64-char hex secret; keep private)*
   - `WHATSAPP_ADMINS` = `919876543210` *(digits only, international format)*
   - `STORAGE_BACKEND` = `gridfs`
   - `STORAGE_DIR` = `./storage`
   - `MAX_UPLOAD_MB` = `15`
   - `SESSION_TTL_HOURS` = `24`
   - `LOG_LEVEL` = `INFO`

---

## Step 3: Configure Baileys WhatsApp Gateway Web Service (Free)
1. Render Dashboard -> **New + -> Web Service** -> same GitHub repo.
2. Settings:
   - **Runtime**: `Node` | **Root Directory**: `whatsapp-gateway` | **Plan**: `Free`
   - **Build Command**: `npm ci --omit=dev`
   - **Start Command**: `npm start`
   - **Health Check Path**: `/health`
3. Environment Variables:
   - `NODE_VERSION` = `20`
   - `BACKEND_URL` = `https://<your-backend-service>.onrender.com` *(HTTPS required, no trailing slash)*
   - `INTERNAL_API_TOKEN` = *(exact same secret as Step 2)*
   - `AUTH_DIR` = `./auth_info_baileys`
   - `WHATSAPP_PAIRING_PHONE` = *(optional: bot's phone digits for 8-char pairing code in logs)*
   - `BACKEND_TIMEOUT_MS` = `65000`
   - `LOG_LEVEL` = `info`

---

## Step 4: Pair WhatsApp Once
1. Open `ktu-study-bot-gateway` -> **Logs** on Render.
2. Either scan the QR code or enter the 8-character **WhatsApp Pairing Code** (`XXXX-XXXX`) on your phone (**WhatsApp -> Settings -> Linked Devices -> Link a Device**).
3. After `WhatsApp linked and connected`, `authSync.js` automatically syncs credentials to MongoDB `whatsapp_auth` so future restarts restore without re-pairing.

---

## Backup, Recovery & Secret Rotation
- **MongoDB Backup**: Use `mongodump --uri="<DATABASE_URL>"` periodically to back up `resources`, `fs.files`, `fs.chunks`, `resource_requests`, and `platform_users`.
- **Docker/VPS Mode**: For self-hosted Docker (`docker-compose.yml`), keep `STORAGE_BACKEND=local` and mount persistent volumes for `/app/storage` and `/app/auth_info_baileys`.
- **Rotate `INTERNAL_API_TOKEN`**: Generate a new random secret, update it in both Render services' **Environment** tabs, and trigger a deploy on both.
