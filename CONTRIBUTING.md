# Contributing to KTU Study Bot (WhatsApp Edition)

Thank you for your interest in contributing to **KTU Study Bot**! This project is licensed under the **GNU General Public License v3.0** ([LICENSE](LICENSE)).

---

## 1. Local Development Setup

### Prerequisites
- **Python** 3.11+ (tested on 3.12)
- **Node.js** 20+ and **npm**
- **MongoDB** (local MongoDB 7+ or MongoDB Atlas M0 for live DB runs; **not required** for mocked unit tests)

### Backend Setup
```bash
python -m venv .venv
# Windows PowerShell: .venv\Scripts\Activate.ps1
# Linux/macOS:        source .venv/bin/activate
pip install -r requirements-dev.txt
```

### WhatsApp Gateway Setup
```bash
cd whatsapp-gateway
npm ci
cd ..
```

### Environment Configuration
```bash
cp .env.example .env
cp whatsapp-gateway/.env.example whatsapp-gateway/.env
```
> **Never commit** `.env`, `whatsapp-gateway/.env`, `whatsapp-gateway/auth_info_baileys/`, or real phone numbers/tokens.

---

## 2. Running Tests & Checks

All pull requests must pass both mocked test suites and syntax checks:

```bash
# Python syntax & unit/API tests (uses FakeMongoDB & FakeGridFSBucket)
python -m compileall -q backend data
pytest -v backend/tests

# Node.js syntax & unit tests (uses mocked Baileys & fetch)
cd whatsapp-gateway
node --check src/*.js
npm test
```

---

## 3. Pull Request & Issue Guidelines

- **Keep concerns separated**: WhatsApp protocol logic stays in `whatsapp-gateway/`, while KTU business logic, state machines, and database access stay in `backend/`.
- **Preserve backwards compatibility**: Keep both interactive button/list menus and typed-number fallback working.
- **Document mocked vs live testing**: Clearly state in your PR whether changes were tested with mocks only or against a live MongoDB / WhatsApp test account.
- **Bug reports & feature requests**: Open a GitHub Issue with reproduction steps, environment details (OS, Python/Node versions), and sanitized logs (redact any tokens, JIDs, or database URIs).
