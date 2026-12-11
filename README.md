# KTU Study Bot — WhatsApp Edition

A WhatsApp-only KTU B.Tech study companion built with a **Node.js (`@whiskeysockets/baileys`) WhatsApp gateway**, a **Python (FastAPI) backend**, **PostgreSQL (`asyncpg`)**, and persistent local file storage (`storage/resources/`). Students do **not** scan a QR code: only the bot owner links the WhatsApp account once via Linked Devices.

> **Unofficial integration notice:** `@whiskeysockets/baileys` is an unofficial WhatsApp Web client, not an official Meta API. Automated messaging may violate WhatsApp's terms of service and carries account restriction risk. Use a dedicated test number rather than a personal account.

## Architecture

- **`whatsapp-gateway/`**: Node.js (ESM) + Baileys. Manages QR pairing, linked-device session persistence (`auth_info_baileys/`), exponential-backoff reconnection, private-chat filtering, rate limiting, document upload/download, and outbound delivery.
- **`backend/`**: FastAPI internal API, SQL migrations (`backend/app/database/migrations/`), conversation state machine, KTU subject catalogue search, admin workflows, rate limiting, and authenticated file streaming (`/internal/files/{id}`).
- **`data/`**: KTU B.Tech subject catalogues across CSE, ECE, EEE, ICE, ME, and Civil (418 subjects).
- **`storage/resources/`**: Persistent storage for uploaded PDFs, DOCX, PPTX, and ZIP resources.

## Requirements

- **Node.js** 20+ and npm
- **Python** 3.11+
- **PostgreSQL** 14+ (or Docker Compose)
- A WhatsApp account for the linked device

## Quick Start (Local)

### 1. Configure environment

```bash
cp .env.example .env
cp whatsapp-gateway/.env.example whatsapp-gateway/.env
```

Set `DATABASE_URL`, `INTERNAL_API_TOKEN` (must match in both `.env` files), and `WHATSAPP_ADMINS` (digits only, international format, e.g. `919876543210`).

### 2. Start Python backend

```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.api.main:app --app-dir backend --host 127.0.0.1 --port 8000
```

Health check: `http://127.0.0.1:8000/health`

### 3. Start WhatsApp gateway

```bash
cd whatsapp-gateway
npm install
npm start
```

On first launch, scan the terminal QR code from WhatsApp on the owner phone: **Settings -> Linked Devices -> Link a Device**. Session credentials are stored in `whatsapp-gateway/auth_info_baileys/` (never commit or share).

## Student Commands & Navigation

- `Hi` / `Hello` / `menu` / `home` — welcome menu
- `1` — browse `Scheme -> Semester -> Branch -> Subject -> Resource Category`
- `search <query>` — search subjects by code or name and select by number
- `notes <query>` / `pyq <query>` / `model <query>` / `video <query>` — category shortcut
- `trending` or `4` — top requested subjects
- `back` or `0` — previous step
- `help` or `5` — usage guide

## Admin Commands

Only numbers listed in `WHATSAPP_ADMINS` or active in `admin_users` can run:

- `!admin` — command reference
- `!stats` — user, resource, request, and processed-message counts
- `!list [branch]` — list uploaded resources with IDs
- `!requests` — view open missing-resource requests
- `!upload <category> <year> <branch> <sem> <subject>` — then send a document (or `https://` URL for `video`)
- `!delete <category> <year> <branch> <sem> <subject>` or `!delete id <resource_id>` — remove DB records and disk files
- `!broadcast <message>` — send announcement to all users (requires `CONFIRM`)
- `!addadmin <phone>` / `!removeadmin <phone>` — manage database admins

## Running Tests

```bash
# Python backend tests (mocked PostgreSQL)
pytest -v backend/tests

# Node.js gateway tests (mocked Baileys & fetch)
cd whatsapp-gateway && npm test
```

## Deployment

See [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) for Linux VPS & Docker Compose setup, backup/recovery, and security hardening.
