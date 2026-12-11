# KTU Study Bot (WhatsApp-Only) — System Architecture

## 1. High-Level Design

KTU Study Bot uses a **two-service decoupled architecture** with a strict separation of concerns:

- **WhatsApp Gateway (`whatsapp-gateway/`)**: Node.js (ESM) + `@whiskeysockets/baileys`. Owns WhatsApp Web socket lifecycle, QR code pairing, linked-device credentials (`auth_info_baileys/`), private-chat filtering, media download/upload, and outbound message delivery. Contains **zero** academic business logic.
- **Python Backend (`backend/`)**: FastAPI + `asyncpg` + PostgreSQL. Owns internal API authentication, student conversation state machine, KTU subject catalogue lookup (`data/`), resource metadata & request tracking, admin workflows, and file storage (`storage/resources/`). Contains **zero** WhatsApp protocol dependencies.

```text
+-------------------+         +-----------------------------+         +------------------------+
|  Student / Admin  | <-----> |  WhatsApp Gateway (Node.js) | <-----> | Python Backend (FastAPI)|
|   WhatsApp App    |  WA Web |  Baileys + Message Handler  |  HTTP   |  State Machine + API   |
+-------------------+         +-----------------------------+  Bearer +------------------------+
                                                                           |              |
                                                                           v              v
                                                                     +----------+   +-----------+
                                                                     |PostgreSQL|   | storage/  |
                                                                     |(asyncpg) |   | resources/|
                                                                     +----------+   +-----------+
```

---

## 2. Component Breakdown

### 2.1 WhatsApp Gateway (`whatsapp-gateway/src/`)
- **`index.js`**: Entry point; validates `INTERNAL_API_TOKEN` and handles `SIGINT`/`SIGTERM` graceful shutdown.
- **`connection.js`**: Initializes `useMultiFileAuthState('./auth_info_baileys')`, creates `makeWASocket`, renders QR via `qrcode-terminal`, persists `creds.update`, and triggers reconnects on non-`loggedOut` closures.
- **`messageHandler.js`**: Listens to `messages.upsert` (`type === 'notify'`). Filters out `fromMe`, group JIDs (`@g.us`), and `status@broadcast`. Extracts text/captions or downloads `documentMessage` buffers, forwards to FastAPI via `backendClient.js`, and dispatches returned `text` and `document` messages.
- **`backendClient.js`**: Wraps `fetch` calls to `POST /internal/message` (JSON) and `POST /internal/upload` (multipart `FormData`) with `Authorization: Bearer <INTERNAL_API_TOKEN>`.

### 2.2 Python Backend (`backend/app/`)
- **`config.py`**: Loads `.env` from repository root (`DATABASE_URL`, `INTERNAL_API_TOKEN`, `WHATSAPP_ADMINS`, `STORAGE_DIR`, `MAX_UPLOAD_MB`).
- **`api/main.py`**: FastAPI application exposing:
  - `GET /health` (unauthenticated health probe)
  - `POST /internal/message` (Bearer-protected text message handler)
  - `POST /internal/upload` (Bearer-protected multipart file upload, extension allowlist, size limit)
- **`core/catalog.py`**: Wraps `data.DATA` (`cse`, `ece`, `eee`, `ice`, `me`, `civil`), `SCHEMES`, `BRANCHES`, `CATEGORIES`, and `parse_subject()`.
- **`database/db.py`**: Manages `asyncpg` connection pool and initializes tables on startup.
- **`services/chatbot.py`**: Implements the conversational state machine (`home` → `scheme` → `semester` → `branch` → `subject` → `category`, plus `await_upload`), resource delivery, request logging, and `!admin`/`!stats`/`!list`/`!upload`/`!delete` commands.

---

## 3. Data Model (PostgreSQL)

- **`platform_users`**: `id`, `platform_user_id` (WhatsApp JID, unique), `display_name`, `created_at`, `last_seen_at`.
- **`conversations`**: `platform_user_id` (PK), `state` (JSONB), `updated_at`.
- **`resources`**: `id`, `category`, `year`, `branch`, `semester`, `subject`, `storage_path`, `file_name`, `video_url`, `legacy_telegram_file_id`, `created_at`. Indexed on `(category, year, branch, semester, subject)`.
- **`resource_requests`**: `id`, `platform_user_id`, `category`, `year`, `branch`, `semester`, `subject`, `created_at`.

---

## 4. Security & Trust Boundaries

- **Public/Untrusted Boundary**: WhatsApp users messaging the linked number. Only private chats are processed; admin commands are restricted to phone numbers in `WHATSAPP_ADMINS`.
- **Internal Boundary**: `whatsapp-gateway` → `backend` over `127.0.0.1:8000` (or private network) authenticated via `INTERNAL_API_TOKEN` using `secrets.compare_digest`. `/internal/*` must never be exposed to the public internet.
- **Sensitive Assets**: `whatsapp-gateway/auth_info_baileys/` (WhatsApp session keys), `.env` files, PostgreSQL credentials, and `storage/resources/`.
