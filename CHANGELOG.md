# Changelog

All notable changes to **KTU Study Bot (WhatsApp Edition)** are documented in this file.

## [Unreleased] — Open-Source Readiness
- Added `.github/workflows/ci.yml` running Python `compileall` + `pytest` and Node.js `node --check` + `npm test`.
- Added `CONTRIBUTING.md`, `SECURITY.md`, `CHANGELOG.md`, `requirements-dev.txt`, and `FINAL_OPEN_SOURCE_READINESS_REPORT.md`.
- Removed unused PostgreSQL SQL migration directory (`backend/app/database/migrations/`).
- Sanitized `Content-Disposition` filename headers on GridFS downloads (`backend/app/api/main.py`).
- Added tests for MongoDB `DATABASE_URL` failure, `/health` degraded mode, rate limiting, and non-admin command blocking (20 Python tests, 20 Node.js tests).
- Unified all project documentation (`ARCHITECTURE.md`, `TEST_REPORT.md`, `DEPLOYMENT_GUIDE.md`, `RENDER_DEPLOYMENT_NOTES.md`, `README.md`) to match the MongoDB + GridFS + Interactive/Poll implementation.

## [1.2.0] — 2026-12-12
- Migrated database persistence from PostgreSQL (`asyncpg`) to **MongoDB** (`pymongo` `AsyncMongoClient` + `dnspython`).
- Added **MongoDB GridFS** (`STORAGE_BACKEND=gridfs`) with chunked streaming downloads and `!delete` cleanup, while preserving `STORAGE_BACKEND=local` for Docker/VPS.
- Added **Persistent Baileys Auth Sync** (`whatsapp-gateway/src/authSync.js` + `GET`/`PUT`/`DELETE /internal/auth-state`) and automatic `401` (`loggedOut`) recovery capped at 3 attempts.
- Added **Native WhatsApp Interactive Menus** (`NativeFlowMessage` `quick_reply` & `single_select` + Poll support + typed fallback).
- Added **Automatic Waiting-Student Notifications** when an admin uploads matching document or video resources.

## [1.1.0] — 2026-12-11
- Added Render Free deployment support (`render.yaml`, `healthServer.js`, cold-start retries, `WHATSAPP_PAIRING_PHONE` pairing-code support).
- Added Docker Compose (`docker-compose.yml`, `backend/Dockerfile`, `whatsapp-gateway/Dockerfile`).
- Fixed subject search `NameError`, upload authorization ordering, MIME type handling, disk cleanup on `!delete`, and added initial `pytest` and `node --test` suites.
