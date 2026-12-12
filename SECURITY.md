# Security Policy

## Reporting a Vulnerability

Please **do not** open a public GitHub issue for security vulnerabilities.

Instead, report security issues privately using **GitHub Security Advisories** (`Security -> Advisories -> Report a vulnerability` on this repository) or by contacting the maintainer directly (`nssnodex@gmail.com`). Include:
- Affected file(s) and endpoint(s)
- Steps to reproduce or proof-of-concept
- Potential impact

---

## Security Architecture & Controls

- **Internal API Authentication**: All `/internal/*` FastAPI endpoints require `Authorization: Bearer <INTERNAL_API_TOKEN>` validated with `secrets.compare_digest`.
- **Admin Authorization**: Admin commands (`!upload`, `!delete`, `!stats`, `!list`, `!requests`, `!broadcast`, `!addadmin`, `!removeadmin`) verify the sender's normalized phone number against `WHATSAPP_ADMINS` and active `admin_users` records.
- **Upload Security**: Admin state is verified *before* writing bytes to disk or GridFS; extensions are restricted to `.pdf`, `.doc`, `.docx`, `.ppt`, `.pptx`, `.zip`; files are size-capped (`MAX_UPLOAD_MB`) and stored under UUID filenames with `STORAGE_DIR` path-jail checks.
- **Auth-State Protection**: `GET`/`PUT`/`DELETE /internal/auth-state` enforces a strict flat `.json` filename allowlist (`AUTH_FILENAME_RE`), rejects path traversal (`..`, `/`, `\`), validates `creds.json` presence, and requires `https://` for remote `BACKEND_URL`s.

## Known Security & Operational Limitations

1. **Unofficial WhatsApp Integration**: `@whiskeysockets/baileys` is an unofficial WhatsApp Web client; automated messaging carries account suspension risk.
2. **In-Memory Rate Limiter**: `SlidingWindowRateLimiter` resets on container restart and assumes a single backend instance.
3. **Public Render Routing**: On Render Free, gateway-to-backend traffic traverses public HTTPS; `INTERNAL_API_TOKEN` must be kept long, random, and rotated if exposed.
