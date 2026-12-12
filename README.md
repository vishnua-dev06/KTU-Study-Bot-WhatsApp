# KTU Study Bot — WhatsApp Edition

[![CI](https://github.com/vishnua-dev06/KTU-Study-Bot-WhatsApp/actions/workflows/ci.yml/badge.svg)](https://github.com/vishnua-dev06/KTU-Study-Bot-WhatsApp/actions/workflows/ci.yml)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)

A WhatsApp-only KTU B.Tech study companion built with a **Node.js (`@whiskeysockets/baileys`) WhatsApp gateway**, a **Python (FastAPI) backend**, **MongoDB** (`pymongo` `AsyncMongoClient` + GridFS), and optional local disk storage. Students do **not** scan a QR code: only the bot owner links the WhatsApp account once via Linked Devices or Pairing Code.

> **Unofficial integration notice:** `@whiskeysockets/baileys` is an unofficial WhatsApp Web client, not an official Meta API. Automated messaging may violate WhatsApp's terms of service and carries account restriction risk. Use a dedicated test number rather than a personal account.

## Architecture

- **`whatsapp-gateway/`**: Node.js (ESM) + Baileys. Manages QR/pairing-code login, MongoDB-synced auth persistence (`authSync.js`), native single-select WhatsApp Poll menus + vote decryption (`messageHandler.js`), exponential-backoff reconnection, private-chat filtering, rate limiting, and document delivery.
- **`backend/`**: FastAPI internal API, MongoDB index/seed initialization (`db.py`), conversation state machine, KTU subject catalogue search, admin workflows, GridFS/local file streaming (`/internal/files/{id}`), auth-state sync (`/internal/auth-state`), and waiting-student notifications.
- **`data/`**: KTU B.Tech subject catalogues across CSE, ECE, EEE, ICE, ME, and Civil (418 subjects).
- **`storage/resources/`**: Local disk storage when `STORAGE_BACKEND=local` (default for Docker/VPS).

## Key Features

- **Native Tap-to-Select Poll Menus**: Welcome, Scheme, Semester, Branch, Subject (chunked at 12 options max), Resource Category, and Search Results render as single-select WhatsApp Polls, with full typed-number and text-command fallback (`search`, `notes`, `back`, `menu`).
- **Dual Storage Backend**: `STORAGE_BACKEND=gridfs` (recommended for Render Free; stores files in MongoDB Atlas GridFS, 512 MB M0 free-tier cap) or `STORAGE_BACKEND=local` (default for Docker/VPS).
- **Persistent WhatsApp Auth Sync**: Syncs Baileys `auth_info_baileys/` credentials to MongoDB `whatsapp_auth` so Render Free restarts restore the session automatically.
- **Auto-Notify Waiting Students**: When an admin uploads a document or video URL, students with matching open `resource_requests` are notified automatically once.

## Student Commands & Navigation

- `Hi` / `Hello` / `menu` / `home` — welcome poll menu
- `1` — browse `Scheme -> Semester -> Branch -> Subject -> Resource Category`
- `search <query>` — search subjects by code or name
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
- `!delete <category> <year> <branch> <sem> <subject>` or `!delete id <resource_id>` — remove DB records and GridFS/local files
- `!broadcast <message>` — send announcement to all users (requires `CONFIRM`)
- `!addadmin <phone>` / `!removeadmin <phone>` — manage database admins

## Running Tests

```bash
# Python backend tests (mocked MongoDB & FakeGridFSBucket)
pytest -v backend/tests

# Node.js gateway tests (mocked Baileys & fetch)
cd whatsapp-gateway && npm test
```

## Documentation & Governance

- **Architecture**: [ARCHITECTURE.md](ARCHITECTURE.md)
- **Render Free Deployment**: [RENDER_DEPLOYMENT_GUIDE.md](RENDER_DEPLOYMENT_GUIDE.md)
- **Docker / Linux VPS Deployment**: [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md)
- **Contributing**: [CONTRIBUTING.md](CONTRIBUTING.md)
- **Security Policy**: [SECURITY.md](SECURITY.md)
- **Changelog**: [CHANGELOG.md](CHANGELOG.md)
- **License**: GNU General Public License v3.0 ([LICENSE](LICENSE))
- **Secret Rotation**: Generate a new `INTERNAL_API_TOKEN` (`openssl rand -hex 32`), update it simultaneously on both the backend and gateway environments, and restart both services.
