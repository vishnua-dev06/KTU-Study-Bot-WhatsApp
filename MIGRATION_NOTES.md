# Migration Notes (Historical)

- Retained original `data/` subject catalogues (6 branches, 418 subjects) and GNU GPL v3 `LICENSE`.
- Replaced legacy Pyrogram runtime with a Baileys WhatsApp gateway (`whatsapp-gateway/`) and FastAPI backend (`backend/`).
- Replaced numeric Telegram user IDs with WhatsApp JIDs in `platform_users`.
- Migrated database persistence to MongoDB (`pymongo` `AsyncMongoClient`) with GridFS (`STORAGE_BACKEND=gridfs`) and local disk (`STORAGE_BACKEND=local`) support.
- Telegram `file_id` values are not transferable; original files must be uploaded via the admin `!upload` workflow.
