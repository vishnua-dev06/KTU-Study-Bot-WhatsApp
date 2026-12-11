import logging
from pathlib import Path
import asyncpg
from app.config import ADMINS, DATABASE_URL

logger = logging.getLogger(__name__)

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"
MIGRATION_LOCK_ID = 84729103
pool: asyncpg.Pool | None = None


async def run_migrations(conn: asyncpg.Connection) -> list[str]:
    """Apply pending SQL migrations in lexical order under a PostgreSQL advisory lock."""
    await conn.execute("SELECT pg_advisory_lock($1)", MIGRATION_LOCK_ID)
    try:
        await conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version TEXT PRIMARY KEY,
                applied_at TIMESTAMPTZ DEFAULT NOW()
            );
            """
        )
        applied_rows = await conn.fetch("SELECT version FROM schema_migrations")
        applied = {r["version"] for r in applied_rows}
        executed: list[str] = []

        if not MIGRATIONS_DIR.exists():
            return executed

        for sql_file in sorted(MIGRATIONS_DIR.glob("*.sql")):
            version = sql_file.name
            if version in applied:
                continue
            sql = sql_file.read_text(encoding="utf-8")
            async with conn.transaction():
                await conn.execute(sql)
                await conn.execute(
                    "INSERT INTO schema_migrations(version) VALUES($1) ON CONFLICT DO NOTHING",
                    version,
                )
            executed.append(version)
            logger.info("Applied database migration: %s", version)

        for admin_phone in ADMINS:
            await conn.execute(
                """
                INSERT INTO admin_users(phone_number, added_by, is_active)
                VALUES($1, 'env', TRUE)
                ON CONFLICT (phone_number) DO UPDATE SET is_active = TRUE
                """,
                admin_phone,
            )

        return executed
    finally:
        await conn.execute("SELECT pg_advisory_unlock($1)", MIGRATION_LOCK_ID)


async def connect():
    global pool
    if not DATABASE_URL:
        raise RuntimeError("DATABASE_URL is missing")
    dsn = DATABASE_URL.replace("postgres://", "postgresql://", 1)
    pool = await asyncpg.create_pool(
        dsn, min_size=1, max_size=5, command_timeout=30
    )
    async with pool.acquire() as conn:
        await run_migrations(conn)


async def close():
    global pool
    if pool:
        await pool.close()
        pool = None


def get_pool():
    if pool is None:
        raise RuntimeError("Database is not initialized")
    return pool
