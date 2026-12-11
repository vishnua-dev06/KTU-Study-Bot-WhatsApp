# Render Free Deployment Guide — KTU Study Bot (WhatsApp Edition)

This guide explains how to deploy **KTU Study Bot (WhatsApp-only)** on **Render Free Tier (₹0/month)** for **testing and demonstration only**, without Docker Desktop on your Windows laptop.

> **Important Free-Tier Expectations:**  
> Render Free Web Services sleep after **15 minutes of inactivity** and have an **ephemeral filesystem**. This setup is **not** 24/7 production hosting. See [RENDER_DEPLOYMENT_NOTES.md](RENDER_DEPLOYMENT_NOTES.md) for all limitations and workarounds.

---

## Prerequisites

1. A GitHub repository containing this project (do **not** commit `.env`, `auth_info_baileys/`, or `storage/resources/`).
2. A free [Render](https://render.com) account.
3. A dedicated test WhatsApp number for QR pairing (do not use your primary personal WhatsApp account).
4. A strong random secret for `INTERNAL_API_TOKEN` (generate locally in PowerShell):
   ```powershell
   -join ((1..32) | ForEach-Object { "{0:x2}" -f (Get-Random -Maximum 256) })
   ```

---

## Option A: Deploy via Render Blueprint (`render.yaml`)

1. Push the repository (including [render.yaml](render.yaml)) to GitHub.
2. In Render Dashboard, click **New + -> Blueprint**, select your repository, and approve creating:
   - `ktu-study-bot-db` (PostgreSQL, Free)
   - `ktu-study-bot-backend` (Python Web Service, Free)
   - `ktu-study-bot-gateway` (Node.js Web Service, Free)
3. When prompted for `sync: false` environment variables:
   - On `ktu-study-bot-backend`:
     - `INTERNAL_API_TOKEN`: paste your generated 64-char hex secret.
     - `WHATSAPP_ADMINS`: your WhatsApp admin phone number(s), digits only, international format (e.g. `919876543210`).
   - On `ktu-study-bot-gateway`:
     - `INTERNAL_API_TOKEN`: paste the **exact same** secret.
     - `BACKEND_URL`: temporarily set `http://127.0.0.1:8000`, then update it to the backend's public `https://ktu-study-bot-backend.onrender.com` URL once the backend is created.

---

## Option B: Manual Service-by-Service Setup

### Step 1: Prepare MongoDB Atlas (Free M0)
1. Create a free **M0 Cluster** on [MongoDB Atlas](https://www.mongodb.com/atlas).
2. In **Network Access**, allow `0.0.0.0/0` (required for Render's dynamic outbound IPs).
3. In **Database Access**, create a database user with an alphanumeric password.
4. Copy the **Drivers (Python)** connection string (`mongodb+srv://...`).

### Step 2: Create FastAPI Backend Web Service (Free)
1. Render Dashboard -> **New + -> Web Service**.
2. Connect your GitHub repo.
3. Configure:
   - **Name**: `ktu-study-bot-backend`
   - **Runtime**: `Python 3`
   - **Plan**: `Free`
   - **Build Command**: `pip install -r requirements.txt`
   - **Start Command**: `uvicorn app.api.main:app --app-dir backend --host 0.0.0.0 --port $PORT`
   - **Health Check Path**: `/health`
4. Add Environment Variables:
   - `PYTHON_VERSION` = `3.12.10`
   - `DATABASE_URL` = *(your `mongodb+srv://...` URI from Step 1)*
   - `MONGODB_DB_NAME` = `ktu_study_bot`
   - `INTERNAL_API_TOKEN` = *(your generated secret)*
   - `WHATSAPP_ADMINS` = `919876543210`
   - `STORAGE_DIR` = `./storage`
   - `MAX_UPLOAD_MB` = `30`
   - `SESSION_TTL_HOURS` = `24`
   - `LOG_LEVEL` = `INFO`
5. Deploy and verify `https://<your-backend>.onrender.com/health` returns:
   ```json
   {"status":"ok","database":"connected","service":"ktu-study-bot-whatsapp-backend"}
   ```

### Step 3: Create Baileys WhatsApp Gateway Web Service (Free)
1. Render Dashboard -> **New + -> Web Service**.
2. Connect the same GitHub repo.
3. Configure:
   - **Name**: `ktu-study-bot-gateway`
   - **Runtime**: `Node`
   - **Root Directory**: `whatsapp-gateway`
   - **Plan**: `Free`
   - **Build Command**: `npm ci --omit=dev`
   - **Start Command**: `npm start`
   - **Health Check Path**: `/health`
4. Add Environment Variables:
   - `NODE_VERSION` = `20`
   - `BACKEND_URL` = `https://<your-backend>.onrender.com` *(no trailing slash)*
   - `INTERNAL_API_TOKEN` = *(exact same secret as Step 2)*
   - `AUTH_DIR` = `./auth_info_baileys`
   - `BACKEND_TIMEOUT_MS` = `65000`
   - `LOG_LEVEL` = `info`
5. Deploy and open **Logs** on `ktu-study-bot-gateway`.

---

## Step 4: Pair WhatsApp via QR Code

1. Open `ktu-study-bot-gateway` -> **Logs** in the Render Dashboard.
2. Wait for `Scan this QR from WhatsApp -> Linked Devices -> Link a Device`.
3. On your dedicated test phone: **WhatsApp -> Settings -> Linked Devices -> Link a Device** and scan the QR code from the logs.
4. Confirm the logs show `WhatsApp linked and connected` and `https://<your-gateway>.onrender.com/health` shows `"state":"open"`.

---

## Testing the Render Deployment

1. **Wake both services** (if asleep) by opening:
   - `https://<your-backend>.onrender.com/health`
   - `https://<your-gateway>.onrender.com/health`
2. **Test Student Flow**: From another WhatsApp account, message the linked bot number:
   - `Hi` -> Welcome menu
   - `1` -> `2024` -> `Semester 3` -> `ECE` -> `3` -> `1`
   - `search network theory` -> `1`
3. **Test Admin Flow**: From the `WHATSAPP_ADMINS` number:
   - `!admin`
   - `!stats`
   - `!upload notes 2024 ece sem3 pcect303` -> send a small PDF -> verify student can retrieve it.
4. **Verify Auth Protection**: Confirm an unauthenticated `POST https://<your-backend>.onrender.com/internal/message` returns `401 Unauthorized`.
