from pathlib import Path

import time

from psycopg import Connection, connect, OperationalError
from psycopg.rows import dict_row

from app.core.config import settings
import logging


def get_connection() -> Connection:
    return connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        dbname=settings.postgres_db,
        user=settings.postgres_user,
        password=settings.postgres_password,
        row_factory=dict_row,
    )


def _migrate_chat_message_to_chat_id(conn) -> None:
    """
    Normalize chat_message to use only chat_id (FK → chat_session.id).
    Handles: (1) only chat_session_id, (2) both columns, (3) only chat_id.
    Safe to run repeatedly; idempotent.
    """
    logger = logging.getLogger(__name__)
    with conn.cursor() as cur:
        cur.execute(
            """
            SELECT column_name FROM information_schema.columns
            WHERE table_schema = 'public' AND table_name = 'chat_message'
            AND column_name IN ('chat_id', 'chat_session_id')
            """
        )
        rows = cur.fetchall()
    if not rows:
        return
    cols = {row["column_name"] for row in rows}
    has_session_id = "chat_session_id" in cols
    has_chat_id = "chat_id" in cols

    with conn.cursor() as cur:
        if not has_session_id and has_chat_id:
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_chat_message_chat_id ON chat_message(chat_id)"
            )
            conn.commit()
            return

        if has_session_id and not has_chat_id:
            cur.execute(
                "ALTER TABLE chat_message ADD COLUMN chat_id INTEGER REFERENCES chat_session(id) ON DELETE CASCADE"
            )
            cur.execute(
                "UPDATE chat_message SET chat_id = chat_session_id WHERE chat_session_id IS NOT NULL"
            )
            cur.execute("ALTER TABLE chat_message ALTER COLUMN chat_id SET NOT NULL")
            cur.execute("ALTER TABLE chat_message DROP COLUMN IF EXISTS chat_session_id")
            cur.execute("DROP INDEX IF EXISTS idx_chat_message_session")
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_chat_message_chat_id ON chat_message(chat_id)"
            )
            conn.commit()
            logger.info(
                "Migrated chat_message: chat_session_id -> chat_id (added chat_id, dropped chat_session_id)"
            )
            return

        if has_session_id and has_chat_id:
            cur.execute(
                """
                UPDATE chat_message SET chat_id = COALESCE(chat_id, chat_session_id)
                WHERE chat_session_id IS NOT NULL
                """
            )
            cur.execute("ALTER TABLE chat_message DROP COLUMN IF EXISTS chat_session_id")
            cur.execute("DROP INDEX IF EXISTS idx_chat_message_session")
            cur.execute(
                "CREATE INDEX IF NOT EXISTS idx_chat_message_chat_id ON chat_message(chat_id)"
            )
            conn.commit()
            logger.info("Migrated chat_message: dropped chat_session_id, using chat_id only")
            return


def init_db() -> None:
    if not settings.use_postgresql:
        return

    schema_path = Path(__file__).resolve().parents[2] / "schema.sql"
    sql = schema_path.read_text(encoding="utf-8")
    for attempt in range(10):
        try:
            with get_connection() as conn:
                with conn.cursor() as cur:
                    cur.execute(sql)
                conn.commit()
            with get_connection() as conn:
                _migrate_chat_message_to_chat_id(conn)
            # Run additional lightweight startup migrations to ensure optional columns exist
            run_startup_migrations()
            return
        except OperationalError:
            time.sleep(2)
    raise RuntimeError("Database not ready after multiple attempts.")


def run_startup_migrations() -> None:
    """
    Apply non-destructive migrations that ensure older databases are compatible:
    - add otp_code.email column if missing
    - make users.phone nullable
    - backfill otp_code.email from users where possible
    This runs small ALTER/UPDATE statements and is safe to call repeatedly.
    """
    if not settings.use_postgresql:
        return
    logger = logging.getLogger(__name__)
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                # Add email column to otp_code if missing
                try:
                    cur.execute("ALTER TABLE otp_code ADD COLUMN IF NOT EXISTS email TEXT;")
                    logger.info("Ensured otp_code.email column exists")
                except Exception:
                    logger.exception("Failed to add otp_code.email column (continuing)")

                # Make users.phone nullable if not already
                try:
                    cur.execute("ALTER TABLE users ALTER COLUMN phone DROP NOT NULL;")
                    logger.info("Ensured users.phone is nullable")
                except Exception:
                    logger.exception("Failed to alter users.phone nullability (continuing)")

                # Ensure recipe_master has recipe_json column for structured LLM output
                try:
                    cur.execute("ALTER TABLE recipe_master ADD COLUMN IF NOT EXISTS recipe_json JSONB;")
                    logger.info("Ensured recipe_master.recipe_json column exists")
                except Exception:
                    logger.exception("Failed to add recipe_master.recipe_json column (continuing)")

                # Ensure chat_message has recipe_json column (some older DBs might not)
                try:
                    cur.execute("ALTER TABLE chat_message ADD COLUMN IF NOT EXISTS recipe_json JSONB;")
                    logger.info("Ensured chat_message.recipe_json column exists")
                except Exception:
                    logger.exception("Failed to add chat_message.recipe_json column (continuing)")

                # Backfill otp_code.email from users via user_id
                try:
                    cur.execute(
                        """
                        UPDATE otp_code oc
                        SET email = u.email
                        FROM users u
                        WHERE oc.user_id IS NOT NULL
                          AND u.id = oc.user_id
                          AND (oc.email IS NULL OR oc.email = '')
                        """
                    )
                    logger.info("Backfilled otp_code.email from users by user_id")
                except Exception:
                    logger.exception("Failed to backfill otp_code.email from users by user_id (continuing)")

                # Backfill otp_code.email by matching phone where possible
                try:
                    cur.execute(
                        """
                        UPDATE otp_code oc
                        SET email = u.email
                        FROM users u
                        WHERE (oc.email IS NULL OR oc.email = '')
                          AND oc.phone IS NOT NULL
                          AND u.phone IS NOT NULL
                          AND oc.phone = u.phone
                        """
                    )
                    logger.info("Backfilled otp_code.email from users by phone match")
                except Exception:
                    logger.exception("Failed to backfill otp_code.email by phone (continuing)")

            conn.commit()
    except OperationalError:
        logger.exception("Database not ready for startup migrations")
