# KTU Study Bot WhatsApp

A decoupled, WhatsApp-only academic resource assistant for **APJ Abdul Kalam Technological University (KTU)** B.Tech students, built with a **Node.js (Baileys)** WhatsApp gateway, a **Python (FastAPI)** backend, and **MongoDB** (with GridFS and local storage support).

[![CI](https://github.com/vishnua-dev06/KTU-Study-Bot-WhatsApp/actions/workflows/ci.yml/badge.svg)](https://github.com/vishnua-dev06/KTU-Study-Bot-WhatsApp/actions/workflows/ci.yml)
[![License: GPL v3](https://img.shields.io/badge/License-GPLv3-blue.svg)](LICENSE)
![Python 3.11+](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.115%2B-009688?logo=fastapi&logoColor=white)
![Node.js 20+](https://img.shields.io/badge/Node.js-20%2B-339933?logo=nodedotjs&logoColor=white)
![MongoDB](https://img.shields.io/badge/MongoDB-PyMongo%204.9%2B-47A248?logo=mongodb&logoColor=white)
![Baileys](https://img.shields.io/badge/WhatsApp-Baileys%206.7-25D366?logo=whatsapp&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-Compose-2496ED?logo=docker&logoColor=white)

**Repository:** [github.com/vishnua-dev06/KTU-Study-Bot-WhatsApp](https://github.com/vishnua-dev06/KTU-Study-Bot-WhatsApp)

---

## Table of Contents

- [Overview](#overview)
- [Key Features](#key-features)
- [Screenshots and Demonstrations](#screenshots-and-demonstrations)
- [System Architecture](#system-architecture)
- [Technology Stack](#technology-stack)
- [Project Structure](#project-structure)
- [Getting Started](#getting-started)
- [Environment Variables](#environment-variables)
- [Running the Project](#running-the-project)
- [Docker Deployment](#docker-deployment)
- [Cloud & VPS Deployment](#cloud--vps-deployment)
- [Testing](#testing)
- [Security](#security)
- [Contributing](#contributing)
- [Roadmap](#roadmap)
- [Limitations and Known Issues](#limitations-and-known-issues)
- [License](#license)
- [Disclaimer and Acknowledgements](#disclaimer-and-acknowledgements)
- [Maintainer](#maintainer)

---

## Overview

**KTU Study Bot WhatsApp** helps KTU B.Tech students locate and download notes, previous year question papers (PYQs), model papers, and video links directly inside WhatsApp—without installing an extra app or registering on a separate web portal.

Students do **not** scan a QR code. Only the bot maintainer links a dedicated WhatsApp account once via WhatsApp Linked Devices (QR code or 8-character pairing code), after which students message that number directly.

---

## Key Features

### Student Experience
- **Guided Navigation**: Browse step-by-step through `Scheme (2024 / 2019) -> Semester (1–8) -> Branch (CSE, ECE, EEE, ICE, ME, Civil) -> Subject -> Resource Category`.
- **Subject Catalogue**: Includes **418 subjects** across **6 branches** (`data/`).
- **Direct Search & Shortcuts**: Supports `search <query>`, `notes <subject>`, `pyq <subject>`, `model <subject>`, `video <subject>`, `trending`, `back` (`0`), `menu` (`home`), and `help`.
- **Missing-Resource Requests**: When a resource is not yet uploaded, students can record a request and receive an automatic WhatsApp notification once an administrator uploads it.

### WhatsApp Interaction
- **Interactive Button & List Menus**: Uses Baileys `NativeFlowMessage` (`quick_reply` buttons for `<= 3` options and `single_select` list menus for `> 3` options), plus native Poll vote decryption support.
- **Automatic Text Fallback**: Falls back to numbered text menus if interactive sending fails or when `INTERACTIVE_MODE=text` is set.
- **Private-Chat Filtering**: Ignores group chats (`@g.us`), status/broadcast feeds, and self-sent messages.

### Administrator Workflows
- **Role-Based Access**: Restricted to normalized phone numbers configured in `WHATSAPP_ADMINS` or active in the `admin_users` collection.
- **Resource Lifecycle**: `!upload` (documents `.pdf`, `.doc`, `.docx`, `.ppt`, `.pptx`, `.zip` or `https://` video URLs), `!list [branch]`, `!delete` (by metadata or `#id`), `!requests`, `!stats`, and `!broadcast` (requires explicit `CONFIRM`).
- **Audit Trail**: Admin uploads, deletions, broadcasts, and admin-list changes are recorded in `audit_logs`.

### Backend, Persistence & Reliability
- **Dual File Storage**: `STORAGE_BACKEND=gridfs` (MongoDB GridFS chunked streaming, ideal for ephemeral PaaS hosts) or `STORAGE_BACKEND=local` (local/Docker volume `storage/resources/`).
- **Persistent WhatsApp Session Sync**: `authSync.js` restores `creds.json` and key files from MongoDB (`whatsapp_auth`) on startup, debounce-syncs changes, and performs automatic `401` (`loggedOut`) cleanup and recovery (capped at 3 consecutive attempts).
- **Duplicate & Abuse Protection**: Persistent `processed_messages` deduplication in MongoDB, in-memory gateway deduplication, sliding-window rate limiting on both services, and SHA-256 duplicate upload prevention.

---

## Screenshots and Demonstrations

> **Placeholder:** No screenshots or recordings are currently included in this repository.  
> Once captured from a test WhatsApp account, assets can be placed under `docs/assets/` and embedded here with relative paths.

---

## System Architecture

The gateway and backend are decoupled over authenticated HTTP/HTTPS (`Authorization: Bearer <INTERNAL_API_TOKEN>`):

```mermaid
flowchart LR
    S["Student / Admin\n(WhatsApp)"] <-->|"WhatsApp Web\n(Baileys)"| GW["Node.js WhatsApp Gateway\n(whatsapp-gateway/)"]
    GW -->|"Bearer Token\n/internal/message\n/internal/upload\n/internal/files/{id}\n/internal/auth-state"| API["Python FastAPI Backend\n(backend/)"]
    API <-->|"AsyncMongoClient"| DB[("MongoDB\nCollections")]
    API <-->|"STORAGE_BACKEND=gridfs"| GFS[("MongoDB GridFS\nfs.files / fs.chunks")]
    API <-->|"STORAGE_BACKEND=local"| FS[("Local Disk\nstorage/resources/")]
    API -->|"Read-only"| CAT["Subject Catalogue\ndata/ (418 subjects)"]
```

- **WhatsApp Gateway (`whatsapp-gateway/`)**: Owns the Baileys WebSocket lifecycle, pairing/QR login, `authSync.js` session synchronization, interactive menu rendering, rate limiting, and `/health` HTTP endpoint.
- **FastAPI Backend (`backend/`)**: Owns internal API authorization, conversation state (`conversations` with `SESSION_TTL_HOURS` expiry), subject search, admin logic, GridFS/local file streaming, and waiting-student notification generation.
- **MongoDB**: Stores `platform_users`, `resources`, `resource_requests`, `conversations`, `processed_messages`, `admin_users`, `audit_logs`, `resource_categories`, `counters`, `whatsapp_auth`, and GridFS chunks.
- **Storage Fallback**: When `STORAGE_BACKEND=local`, files are written to `STORAGE_DIR/resources/` with path-jail validation; `GET /internal/files/{resource_id}` serves GridFS when `gridfs_file_id` is present and falls back to `storage_path` on disk.

For sequence diagrams and detailed collection schemas, see [ARCHITECTURE.md](ARCHITECTURE.md).

---

## Technology Stack

| Component | Technology | Responsibility |
| :--- | :--- | :--- |
| Backend Framework | Python 3.11+, FastAPI (`>=0.115,<1`), Uvicorn | Internal REST API, lifespan management, file streaming |
| Database & File Store | MongoDB, PyMongo (`>=4.9,<5`, `AsyncMongoClient`, `AsyncGridFSBucket`) | Persistence, indexes, GridFS binary storage |
| Validation & Config | Pydantic (`>=2.7,<3`), `python-dotenv`, `python-multipart` | Request schemas, `.env` loading, multipart uploads |
| WhatsApp Gateway | Node.js 20+ (ESM), `@whiskeysockets/baileys` (`^6.7.18`, locked `6.7.24`) | WhatsApp Web socket, pairing, interactive menus, media transfer |
| Gateway Utilities | `pino`, `qrcode-terminal`, `dotenv`, `node:http` | Structured logging, terminal QR rendering, health server |
| Containerization & CI | Docker, Docker Compose, GitHub Actions | Local/VPS orchestration and automated CI checks |

---

## Project Structure

```text
KTU-Study-Bot-WhatsApp/
├── .github/workflows/
│   └── ci.yml                       # GitHub Actions CI (Python + Node.js + config checks)
├── backend/
│   ├── app/
│   │   ├── api/main.py              # FastAPI app, auth, upload/download, auth-state endpoints
│   │   ├── core/catalog.py          # Subject catalogue loader and deterministic search
│   │   ├── database/db.py           # AsyncMongoClient lifecycle, indexes, GridFS bucket helper
│   │   ├── services/
│   │   │   ├── chatbot.py           # State machine, interactive menus, admin & notifications
│   │   │   └── rate_limiter.py      # Sliding-window per-user rate limiter
│   │   └── config.py                # Environment configuration
│   ├── tests/                       # pytest suite (mocked MongoDB & GridFS)
│   └── Dockerfile                   # Backend container image
├── data/                            # KTU subject catalogues (CSE, ECE, EEE, ICE, ME, Civil)
├── storage/                         # Local upload directory (when STORAGE_BACKEND=local)
├── whatsapp-gateway/
│   ├── src/
│   │   ├── authSync.js              # MongoDB auth restore, debounced sync & 401 cleanup
│   │   ├── backendClient.js         # HTTP client with cold-start retry
│   │   ├── connection.js            # Baileys socket lifecycle, pairing & 401 recovery
│   │   ├── healthServer.js          # HTTP /health and /status server
│   │   ├── index.js                 # Gateway entrypoint & graceful shutdown
│   │   └── messageHandler.js        # Filters, dedup, interactive menus, vote & reply handling
│   ├── test/gateway.test.js         # Node.js built-in test suite (mocked Baileys & fetch)
│   ├── .env.example                 # Gateway environment template
│   ├── Dockerfile                   # Gateway container image
│   ├── package.json
│   └── package-lock.json
├── .env.example                     # Backend environment template
├── ARCHITECTURE.md                  # Detailed architecture & Mermaid diagrams
├── CHANGELOG.md                     # Version history
├── CONTRIBUTING.md                  # Contributor setup & PR guidelines
├── DEPLOYMENT_GUIDE.md              # Docker & Linux VPS deployment guide
├── RENDER_DEPLOYMENT_GUIDE.md       # Render Free deployment guide
├── SECURITY.md                      # Security controls & vulnerability reporting
├── TEST_REPORT.md                   # Detailed test execution report
├── docker-compose.yml               # Local/VPS Docker stack (MongoDB + Backend + Gateway)
├── render.yaml                      # Render Blueprint (Free tier)
├── requirements.txt                 # Production Python dependencies
└── requirements-dev.txt             # Development & test Python dependencies
```

---

## Getting Started

### Prerequisites
- **Python**: 3.11+ (tested on 3.12.10; `render.yaml` pins `3.12.10`)
- **Node.js**: 20+ (`engines.node >= 20` in `whatsapp-gateway/package.json`) and **npm**
- **MongoDB**: MongoDB 7+ locally or a free MongoDB Atlas M0 cluster *(not required for mocked unit tests)*
- **Git**

### Installation

1. **Clone the repository**
   ```bash
   git clone https://github.com/vishnua-dev06/KTU-Study-Bot-WhatsApp.git
   cd KTU-Study-Bot-WhatsApp
   ```

2. **Create and activate a Python virtual environment, then install backend dependencies**
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # Linux / macOS:
   source .venv/bin/activate

   pip install -r requirements-dev.txt
   ```
   *(Use `pip install -r requirements.txt` for production-only installs.)*

3. **Install WhatsApp gateway dependencies**
   ```bash
   cd whatsapp-gateway
   npm ci
   cd ..
   ```

4. **Configure environment files**
   ```bash
   cp .env.example .env
   cp whatsapp-gateway/.env.example whatsapp-gateway/.env
   ```
   Generate a strong shared secret (for example `openssl rand -hex 32`) and set the **same** `INTERNAL_API_TOKEN` in both `.env` files, along with your `DATABASE_URL` and `WHATSAPP_ADMINS`.

---

## Environment Variables

### Backend (`.env`)

| Variable | Description | Required | Example |
| :--- | :--- | :---: | :--- |
| `DATABASE_URL` | MongoDB connection URI (`mongodb://` or `mongodb+srv://`) | Yes | `mongodb+srv://user:pass@cluster.mongodb.net/ktu_study_bot` |
| `MONGODB_DB_NAME` | Fallback database name if omitted in URI path | No | `ktu_study_bot` |
| `INTERNAL_API_TOKEN` | Shared Bearer secret for `/internal/*` endpoints | Yes | `change-me-to-a-64-char-random-hex-secret` |
| `WHATSAPP_ADMINS` | Comma-separated admin phone numbers (digits only) | No | `910000000000` |
| `STORAGE_BACKEND` | File storage backend (`local` or `gridfs`) | No | `local` |
| `STORAGE_DIR` | Local directory for uploaded files (`local` mode) | No | `./storage` |
| `MAX_UPLOAD_MB` | Maximum upload file size in MB (`30` default; `15` on Render) | No | `30` |
| `SESSION_TTL_HOURS` | Conversation inactivity timeout in hours | No | `24` |
| `RATE_LIMIT_MAX_REQUESTS` | Max backend requests per user per window | No | `25` |
| `RATE_LIMIT_WINDOW_SECONDS` | Backend rate-limit window in seconds | No | `60` |
| `LOG_LEVEL` | Python logging level (`INFO`, `DEBUG`, `WARNING`) | No | `INFO` |

### WhatsApp Gateway (`whatsapp-gateway/.env`)

| Variable | Description | Required | Example |
| :--- | :--- | :---: | :--- |
| `INTERNAL_API_TOKEN` | Shared Bearer secret (must match backend) | Yes | `change-me-to-a-64-char-random-hex-secret` |
| `BACKEND_URL` | FastAPI backend URL (`https://` required for remote hosts) | No | `http://127.0.0.1:8000` |
| `PORT` | HTTP health server port (`0.0.0.0:$PORT`) | No | `3000` |
| `AUTH_DIR` | Local Baileys auth directory | No | `./auth_info_baileys` |
| `WHATSAPP_PAIRING_PHONE` | Bot phone digits for 8-char pairing code instead of QR | No | `910000000000` |
| `INTERACTIVE_MODE` | Set to `text` to force plain numbered text menus | No | `""` |
| `AUTH_SYNC_DEBOUNCE_MS` | Debounce delay before syncing auth state to MongoDB | No | `3000` |
| `BACKEND_TIMEOUT_MS` | Backend request timeout in milliseconds | No | `65000` |
| `BACKEND_RETRY_DELAY_MS` | Delay before cold-start retry in milliseconds | No | `3000` |
| `GATEWAY_RATE_LIMIT_MAX` | Max messages per JID per gateway window | No | `25` |
| `GATEWAY_RATE_LIMIT_WINDOW_MS` | Gateway rate-limit window in milliseconds | No | `60000` |
| `LOG_LEVEL` | Pino log level (`info`, `debug`, `warn`) | No | `info` |

---

## Running the Project

Start the backend and gateway in two separate terminals from the repository root:

**Terminal 1 — FastAPI Backend**
```bash
uvicorn app.api.main:app --app-dir backend --host 127.0.0.1 --port 8000
```
Verify health at `http://127.0.0.1:8000/health` (`{"status":"ok","database":"connected",...}`).

**Terminal 2 — WhatsApp Gateway**
```bash
cd whatsapp-gateway
npm start
```
On first launch (when no valid session exists in `AUTH_DIR` or MongoDB `whatsapp_auth`), the gateway prints either a **terminal QR code** or an **8-character pairing code** (if `WHATSAPP_PAIRING_PHONE` is set). Link the dedicated test WhatsApp number via **WhatsApp -> Settings -> Linked Devices -> Link a Device**. Once connected, credentials sync automatically to MongoDB `whatsapp_auth`.

---

## Docker Deployment

The repository includes [docker-compose.yml](docker-compose.yml), [backend/Dockerfile](backend/Dockerfile), and [whatsapp-gateway/Dockerfile](whatsapp-gateway/Dockerfile) configured for `mongo:7` with `STORAGE_BACKEND=local` and persistent volumes (`mongo_data`, `ktu_storage`, `wa_auth`):

```bash
cp .env.example .env
# Edit .env and set INTERNAL_API_TOKEN and WHATSAPP_ADMINS
docker compose up -d --build
docker compose logs -f whatsapp-gateway
```

The backend binds to `127.0.0.1:8000` only so `/internal/*` endpoints are not exposed publicly. See [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) for Linux VPS backup and recovery commands.

---

## Cloud & VPS Deployment

KTU Study Bot supports multiple hosting platforms using `STORAGE_BACKEND=gridfs` (recommended for ephemeral PaaS hosts) or `STORAGE_BACKEND=local` (for Docker/VPS):

| Platform | Config Files | Guide |
| :--- | :--- | :--- |
| **Render (Free Tier)** | `render.yaml` | [RENDER_DEPLOYMENT_GUIDE.md](RENDER_DEPLOYMENT_GUIDE.md) |
| **Docker / Linux VPS (`systemd`)** | `docker-compose.yml`, `Dockerfile`s | [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md) |
| **Railway** | `railway.toml`, `whatsapp-gateway/railway.toml` | [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md#4-railway) |
| **Koyeb** | `backend/Dockerfile`, `whatsapp-gateway/Dockerfile` | [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md#5-koyeb) |
| **Heroku** | `Procfile`, `whatsapp-gateway/Procfile` | [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md#6-heroku) |
| **Fly.io** | `backend/Dockerfile`, `whatsapp-gateway/Dockerfile` | [DEPLOYMENT_GUIDE.md](DEPLOYMENT_GUIDE.md#7-flyio) |

> **Verification Status:** `render.yaml` syntax and cold-start/GridFS/auth-sync logic are verified locally via automated mocked tests, and Render deployment has been tested live by the maintainer. Railway, Koyeb, Heroku, Fly.io, and Docker/VPS configurations are provided using standard platform conventions and require live verification on your target host. See [RENDER_DEPLOYMENT_NOTES.md](RENDER_DEPLOYMENT_NOTES.md) for Render Free trade-offs.

---

## Testing

```bash
# Python syntax & unit/API tests (from repo root)
python -m compileall -q backend data
python -m pytest -v backend/tests

# Node.js syntax & unit tests
cd whatsapp-gateway
node --check src/*.js
npm test
```

### Latest Verified Results
- **Python (`pytest -v backend/tests`)**: **20 passed, 0 failed, 0 skipped** — runs real FastAPI `TestClient` and real `data/` catalogue against **mocked** `FakeMongoDB` and `FakeGridFSBucket`.
- **Node.js (`npm test`)**: **20 passed, 0 failed, 0 skipped** — runs real Node.js ESM and `node:http` health server against **mocked** Baileys sockets/crypto and `fetch`.
- **Unverified by Automated Tests**: Live WhatsApp Web `NativeFlowMessage` rendering, live MongoDB Atlas GridFS survival across a Render restart, and live `401` recovery require testing against a live environment. See [TEST_REPORT.md](TEST_REPORT.md).

---

## Security

- **API & Admin Auth**: All `/internal/*` endpoints enforce Bearer `INTERNAL_API_TOKEN` via `secrets.compare_digest`; admin commands check normalized phone numbers against `WHATSAPP_ADMINS` and `admin_users`.
- **Upload & Header Safety**: Admin state is verified before writing bytes; extensions are restricted to `.pdf`, `.doc`, `.docx`, `.ppt`, `.pptx`, `.zip`; `Content-Disposition` filenames are sanitized; `STORAGE_DIR` paths are jailed.
- **Auth-State Safety**: `/internal/auth-state` enforces a flat `.json` filename allowlist, requires `creds.json`, and `authSync.js` enforces `https://` for remote `BACKEND_URL`s.
- **Vulnerability Reporting**: See [SECURITY.md](SECURITY.md) for private disclosure instructions.

> **Unofficial WhatsApp Integration Warning:** `@whiskeysockets/baileys` is an unofficial WhatsApp Web client, not an official Meta API. Automated messaging may violate WhatsApp's Terms of Service and can result in account restrictions. Always review applicable WhatsApp policies and use a dedicated test number.

---

## Contributing

Contributions are welcome! Please read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request:
1. Fork the repository.
2. Create a feature branch (`git checkout -b feat/your-feature`).
3. Make your changes and add/update tests.
4. Run both `python -m pytest -v backend/tests` and `cd whatsapp-gateway && npm test`.
5. Submit a pull request clearly noting what was tested with mocks vs live services.

---

## Roadmap

Core features (interactive button/list menus, MongoDB + GridFS storage, persistent `whatsapp_auth` sync with `401` recovery, waiting-student notifications, and CI) are already implemented. Planned future improvements:
- **Scheme-Specific Catalogues**: Separate `2019` and `2024` scheme subject lists in `data/` instead of sharing one dictionary.
- **Persistent Notification Outbox**: Retry failed student upload notifications across gateway restarts.
- **External Object Storage Adapter**: Optional S3 / Cloudflare R2 backend for repositories exceeding MongoDB Atlas M0's 512 MB cap.
- **Official WhatsApp Cloud API Adapter**: Optional gateway mode using Meta's official Cloud API for production deployments.

---

## Limitations and Known Issues

- **WhatsApp `NativeFlowMessage` Compatibility**: Unofficial interactive buttons/lists (`quick_reply` / `single_select`) may behave differently across WhatsApp Android/iOS client updates; set `INTERACTIVE_MODE=text` if needed.
- **Live Persistence Verification**: Live MongoDB Atlas GridFS downloads and `whatsapp_auth` restoration across Render container restarts have not yet been verified in an automated live test suite.
- **MongoDB Atlas M0 Cap**: Free-tier storage is capped at 512 MB across all collections and GridFS chunks.
- **In-Memory Caches**: `SlidingWindowRateLimiter`, `sentPolls`, and `sentNotifications` are in-memory and reset on process restart.
- **Render Free Sleep**: Free Web Services spin down after 15 minutes of inactivity, disconnecting WhatsApp until woken.

---

## License

This project is licensed under the **GNU General Public License v3.0** — see the [LICENSE](LICENSE) file for details.

---

## Disclaimer and Acknowledgements

- **Educational Purpose**: Built to help KTU engineering students organize and access academic study materials.
- **Unofficial Integration**: Not affiliated with APJ Abdul Kalam Technological University (KTU), WhatsApp, or Meta.
- **Acknowledgements**: Built with [FastAPI](https://fastapi.tiangolo.com/), [PyMongo](https://pymongo.readthedocs.io/), and [@whiskeysockets/baileys](https://github.com/WhiskeySockets/Baileys).

---

## Maintainer

- **Maintainer:** Vishnu A
- **GitHub:** [@vishnua-dev06](https://github.com/vishnua-dev06)
