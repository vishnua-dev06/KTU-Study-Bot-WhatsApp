# Deployment Guide — KTU Study Bot (Linux VPS & Docker)

## 1. Security Prerequisites
- Never expose FastAPI port `8000` or PostgreSQL port `5432` to the public internet.
- Generate a strong random `INTERNAL_API_TOKEN` (`openssl rand -hex 32`).
- Protect `.env`, `whatsapp-gateway/.env`, and the `auth_info_baileys/` volume (`chmod 700`).
- Use a dedicated WhatsApp number for the linked device.

---

## 2. Docker Compose Deployment (Recommended)

### Step 1: Prepare `.env` at repository root
```bash
cp .env.example .env
nano .env
```
Set:
- `POSTGRES_USER=ktu`
- `POSTGRES_PASSWORD=<strong-password>`
- `POSTGRES_DB=ktu_study_bot`
- `INTERNAL_API_TOKEN=<output-of-openssl-rand-hex-32>`
- `WHATSAPP_ADMINS=919876543210`

### Step 2: Build and start PostgreSQL & Backend
```bash
docker compose up -d --build postgres backend
docker compose logs -f backend
```
Verify health:
```bash
curl -s http://127.0.0.1:8000/health
# Expected: {"status":"ok","database":"connected","service":"ktu-study-bot-whatsapp-backend"}
```

### Step 3: Start WhatsApp Gateway and Pair QR
```bash
docker compose up -d --build whatsapp-gateway
docker compose logs -f whatsapp-gateway
```
Scan the terminal QR code in WhatsApp (**Settings -> Linked Devices -> Link a Device**). Once `WhatsApp linked and connected` appears, detach with `Ctrl+C`.

---

## 3. Bare-Metal Linux VPS Deployment (systemd)

1. Install Python 3.11+, Node.js 20+, and PostgreSQL 14+.
2. Create database and user in `psql`:
   ```sql
   CREATE USER ktu WITH PASSWORD 'STRONG_PASSWORD';
   CREATE DATABASE ktu_study_bot OWNER ktu;
   ```
3. Configure `.env` and `whatsapp-gateway/.env`.
4. Install dependencies:
   ```bash
   python3 -m venv .venv
   .venv/bin/pip install -r requirements.txt
   cd whatsapp-gateway && npm ci --omit=dev && cd ..
   ```
5. Run backend bound to localhost (`127.0.0.1:8000`):
   ```bash
   .venv/bin/uvicorn app.api.main:app --app-dir backend --host 127.0.0.1 --port 8000
   ```
6. Run gateway (`node src/index.js` inside `whatsapp-gateway/`) under `systemd` or `pm2`.

---

## 4. Backup & Recovery

### PostgreSQL Backup
```bash
docker compose exec -T postgres pg_dump -U ktu ktu_study_bot > backup_$(date +%F).sql
```

### Resource Storage & WhatsApp Session Backup
Back up the `ktu_storage` (`storage/resources/`) and `wa_auth` (`auth_info_baileys/`) volumes regularly. If `auth_info_baileys` is lost or logged out, delete the volume contents and re-scan the QR code.
