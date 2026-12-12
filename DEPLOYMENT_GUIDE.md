# Deployment Guide — KTU Study Bot (Linux VPS & Docker)

## 1. Security Prerequisites
- Never expose FastAPI port `8000` or MongoDB port `27017` to the public internet.
- Generate a strong random `INTERNAL_API_TOKEN` (`openssl rand -hex 32`).
- Protect `.env`, `whatsapp-gateway/.env`, and the `auth_info_baileys/` volume (`chmod 700`).
- Use a dedicated WhatsApp test number for the linked device.

---

## 2. Docker Compose Deployment (Recommended for VPS)

### Step 1: Prepare `.env` at repository root
```bash
cp .env.example .env
nano .env
```
Set:
- `INTERNAL_API_TOKEN=<output-of-openssl-rand-hex-32>`
- `WHATSAPP_ADMINS=919876543210`
- `STORAGE_BACKEND=local` *(default in `docker-compose.yml` for persistent Docker volume `/app/storage`)*

### Step 2: Build and start MongoDB & Backend
```bash
docker compose up -d --build mongodb backend
docker compose logs -f backend
```
Verify health:
```bash
curl -s http://127.0.0.1:8000/health
# Expected: {"status":"ok","database":"connected","service":"ktu-study-bot-whatsapp-backend"}
```

### Step 3: Start WhatsApp Gateway and Pair
```bash
docker compose up -d --build whatsapp-gateway
docker compose logs -f whatsapp-gateway
```
Scan the terminal QR code in WhatsApp (**Settings -> Linked Devices -> Link a Device**), or set `WHATSAPP_PAIRING_PHONE` to use an 8-character pairing code.

---

## 3. Bare-Metal Linux VPS Deployment (systemd)

1. Install Python 3.11+, Node.js 20+, and MongoDB 7+ (or use MongoDB Atlas).
2. Configure `.env` and `whatsapp-gateway/.env`.
3. Install dependencies:
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   cd whatsapp-gateway && npm ci --omit=dev && cd ..
   ```
4. Run backend bound to localhost (`127.0.0.1:8000`):
   ```bash
   .venv/bin/uvicorn app.api.main:app --app-dir backend --host 127.0.0.1 --port 8000
   ```
5. Run gateway (`node src/index.js` inside `whatsapp-gateway/`) under `systemd` or `pm2`.

---

## 4. Backup, Recovery & Secret Rotation

### MongoDB Backup
```bash
docker compose exec -T mongodb mongodump --db=ktu_study_bot --archive > backup_$(date +%F).archive
```

### Resource Storage & WhatsApp Session Backup
Back up the `ktu_storage` (`storage/resources/`) and `wa_auth` (`auth_info_baileys/`) volumes regularly. If `auth_info_baileys` is lost or logged out (`401`), the gateway clears stale credentials and requests a fresh pairing.

### Rotating `INTERNAL_API_TOKEN`
Generate a new 32-byte hex token, update `INTERNAL_API_TOKEN` in both backend and gateway `.env` files, and restart both services together.
