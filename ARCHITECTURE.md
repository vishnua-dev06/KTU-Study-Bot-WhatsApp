# KTU Study Bot (WhatsApp-Only) — System Architecture

## 1. System Overview

KTU Study Bot uses a **two-service decoupled architecture** separating WhatsApp Web protocol handling from academic business logic and persistence:

- **WhatsApp Gateway (`whatsapp-gateway/`, Node.js ESM + `@whiskeysockets/baileys` `6.7.24`)**: Manages WhatsApp Web socket lifecycle, QR / Pairing-Code login, MongoDB-synced auth persistence (`authSync.js`), interactive button/list/poll rendering and response extraction, private-chat filtering, per-JID rate limiting, and media upload/download. Contains **zero** KTU academic logic.
- **Python Backend (`backend/`, FastAPI + `pymongo` `AsyncMongoClient`)**: Owns Bearer-authenticated internal APIs, conversation state machine, 6-branch / 418-subject catalogue lookup (`data/`), MongoDB persistence, GridFS or local file storage, admin workflows, and waiting-student notifications. Contains **zero** WhatsApp protocol dependencies.

```mermaid
flowchart LR
    U["Student / Admin (WhatsApp)"] <-->|"WhatsApp Web"| GW["WhatsApp Gateway (Node.js + Baileys)"]
    GW -->|"HTTPS / Bearer Token\nPOST /internal/message\nPOST /internal/upload\nGET /internal/files/{id}\nGET|PUT|DELETE /internal/auth-state"| API["Python Backend (FastAPI)"]
    API <-->|"AsyncMongoClient"| DB[("MongoDB Atlas / MongoDB\nCollections + GridFS")]
    API <-->|"STORAGE_BACKEND=local"| FS[("Local Disk\nstorage/resources/")]
    API -->|"Read-only"| CAT["Subject Catalogue\ndata/ (418 subjects)"]
```

---

## 2. Backend Architecture (`backend/app/`)

- **`config.py`**: Loads `.env`, adds repo root to `sys.path` for `data/` imports, normalizes `WHATSAPP_ADMINS` to digits-only, and configures `STORAGE_BACKEND` (`local` default for Docker/VPS, `gridfs` for Render), `MAX_UPLOAD_MB`, `SESSION_TTL_HOURS`, and rate-limit settings.
- **`api/main.py`**: FastAPI app with `lifespan` startup/shutdown, `secrets.compare_digest` Bearer auth (`authorize`), sliding-window rate limiter, and endpoints:
  - `GET /health` — pings MongoDB and returns `ok` or `degraded`.
  - `POST /internal/message` — processes incoming text/button/poll replies.
  - `POST /internal/upload` — validates admin + `await_upload` state *before* writing bytes, validates extension/size/SHA-256, and persists to GridFS or `storage/resources/`.
  - `GET /internal/files/{resource_id}` — streams GridFS objects in 64 KB chunks (`StreamingResponse`) or serves local files (`FileResponse`) with path-jail & header sanitization.
  - `GET | PUT | DELETE /internal/auth-state` — manages Baileys auth snapshots in `whatsapp_auth`.
- **`core/catalog.py`**: Loads `data/` (6 branches, 418 subjects) and provides deterministic `search_subject()` and `match_subject_in_list()`.
- **`services/chatbot.py`**: Implements the conversational state machine, `interactive_reply()` menu builder, admin commands (`!admin`, `!stats`, `!list`, `!requests`, `!upload`, `!delete`, `!broadcast`, `!addadmin`, `!removeadmin`), and `_fulfill_and_build_notifications()`.
- **`services/rate_limiter.py`**: Thread-safe sliding-window rate limiter keyed by `platform_user_id`.

---

## 3. WhatsApp Gateway Architecture (`whatsapp-gateway/src/`)

- **`index.js`**: Validates `INTERNAL_API_TOKEN`, starts the HTTP health server (`0.0.0.0:$PORT`) for Render compatibility, initializes Baileys, and handles `SIGINT`/`SIGTERM` graceful shutdown.
- **`healthServer.js`**: Lightweight `node:http` server exposing `GET /`, `/health`, and `/status` (never exposing QR codes, tokens, or credentials).
- **`connection.js`**: Restores auth via `authSync.js`, initializes `useMultiFileAuthState`, fetches live WhatsApp Web version (`fetchLatestWaWebVersion`), supports `WHATSAPP_PAIRING_PHONE` pairing codes or terminal QR, wires `getMessage` for poll decryption, and handles single-flight `handleSocketClose()` with `401` (`loggedOut`) auto-cleanup (capped at 3 consecutive recoveries).
- **`authSync.js`**: Restores `AUTH_DIR` atomically on startup (refusing empty/invalid remote snapshots), debounce-syncs updates/deletions every 3s, enforces HTTPS for remote `BACKEND_URL`, and implements `clearAuthState()`.
- **`messageHandler.js`**: Filters private chats (`@g.us`, `@broadcast`, `fromMe` excluded), deduplicates locally (`MAX_SEEN=5000`), enforces gateway rate limits, extracts `NativeFlow`/button/list/poll responses, sends `quick_reply` (<=3 options) or `single_select` (>3 options) with text fallback, and dispatches `notifications` to intended student JIDs.
- **`backendClient.js`**: HTTP client with `65s` default timeout (`BACKEND_TIMEOUT_MS`) and 1-time cold-start retry on `502`/`503`/`504`.

---

## 4. Database & File Storage Architecture (MongoDB)

| Collection | Key Indexes | Purpose |
| :--- | :--- | :--- |
| `platform_users` | `platform_user_id` (unique) | Registered WhatsApp users and `last_seen_at` |
| `resources` | `id` (unique), lookup `(category, year, branch, semester, subject)`, partial unique `(..., file_sha256)` & `(..., video_url)` | Uploaded resource metadata (`gridfs_file_id` or `storage_path`) |
| `resource_requests` | `(subject, status)` | Missing-resource requests (`open` / `fulfilled`) |
| `conversations` | `platform_user_id` (unique) | Persistent user navigation state & TTL timestamp |
| `processed_messages` | `message_id` (unique), `created_at` | Persistent duplicate-message suppression |
| `admin_users` | `phone_number` (unique) | Authorized admin phone numbers |
| `audit_logs` | `created_at` (desc) | Admin upload, delete, broadcast, and admin-change logs |
| `resource_categories` | `code` | Seeded categories (`notes`, `pyq`, `model`, `video`) |
| `counters` | `_id` | Auto-increment integer IDs for `resources.id` |
| `whatsapp_auth` | `filename` (unique) | Base64-encoded Baileys `creds.json` & key files |
| `fs.files` / `fs.chunks` | GridFS default | Binary document chunks when `STORAGE_BACKEND=gridfs` |

---

## 5. Authentication & `401` Recovery Flow

```mermaid
sequenceDiagram
    participant GW as Gateway (Baileys)
    participant BE as Backend (/internal/auth-state)
    participant MDB as MongoDB (whatsapp_auth)

    GW->>BE: GET /internal/auth-state (on startup if local creds missing)
    BE->>MDB: find({})
    MDB-->>BE: creds.json + key files
    BE-->>GW: base64 snapshot
    GW->>GW: Atomic write (.tmp -> rename) into AUTH_DIR
    GW->>GW: Connect WhatsApp socket
    Note over GW,MDB: On DisconnectReason.loggedOut (401)
    GW->>GW: Cancel pending sync & remove AUTH_DIR
    GW->>BE: DELETE /internal/auth-state
    BE->>MDB: delete_many({})
    GW->>GW: Reconnect & request fresh pairing code / QR
```

---

## 6. Student, Admin & Notification Flows

```mermaid
flowchart TD
    S["Student sends Hi / taps button"] --> Menu["Main Menu (Interactive List / Text)"]
    Menu -->|"1 / Tap"| Scheme["Scheme (Quick Reply: 2024 / 2019)"]
    Scheme --> Sem["Semester (1-8)"]
    Sem --> Branch["Branch (CSE/ECE/EEE/ICE/ME/Civil)"]
    Branch --> Subj["Subject (List / Number / Code / Name)"]
    Subj --> Cat["Category (Notes/PYQ/Model/Videos/Request)"]
    Cat -->|"Resource exists"| Deliver["Stream PDF via /internal/files/{id} or Video URL"]
    Cat -->|"Missing"| Req["Save open request + notify admins"]
    Admin["Admin: !upload + PDF or URL"] --> Fulfill["Save resource + mark matching requests fulfilled"]
    Fulfill --> Notify["Gateway sends notification to each waiting student JID"]
```

---

## 7. Deployment & Environment Configuration

- **Render Free (`render.yaml`)**: Both FastAPI (`$PORT`) and Gateway (`$PORT` via `healthServer.js`) run as Free Web Services connected to **MongoDB Atlas M0** with `STORAGE_BACKEND=gridfs` and `MAX_UPLOAD_MB=15`.
- **Docker / Linux VPS (`docker-compose.yml`)**: Runs `mongo:7`, `backend` (`127.0.0.1:8000`), and `whatsapp-gateway` with persistent volumes (`mongo_data`, `ktu_storage`, `wa_auth`) and `STORAGE_BACKEND=local`.
