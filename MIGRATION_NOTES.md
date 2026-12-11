# Migration notes from the uploaded Telegram project

- Retained original `data/` subject catalogues and `LICENSE`.
- Replaced Pyrogram startup/plugins with a Baileys WhatsApp gateway and FastAPI backend.
- Replaced Telegram numeric user IDs with WhatsApp JIDs in `platform_users`.
- Replaced Telegram inline callback navigation with text-based conversation states.
- Telegram `file_id` values are retained only as `legacy_telegram_file_id`; they are not transferable. Original files must be re-uploaded into `storage/`.
- Existing PostgreSQL `resources` table is extended compatibly by adding new columns. Existing rows should be reviewed and original files re-uploaded.
- This code has been syntax-checked locally, but dependency installation, live QR pairing, actual WhatsApp session behavior and PostgreSQL connectivity require testing in your environment.
