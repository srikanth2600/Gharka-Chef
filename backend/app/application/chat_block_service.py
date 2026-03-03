"""
Content blocks for chat messages (text, recipe, video, ad, cta).
"""

from typing import Any

from psycopg.types.json import Json

from app.core.db import get_connection

ALLOWED_BLOCK_TYPES = frozenset({"text", "recipe", "video", "ad", "cta"})


def add_block(
    message_id: int,
    block_type: str,
    content_json: dict[str, Any],
    order: int,
) -> int:
    """Insert a content block for a message. Returns the new block id."""
    if block_type not in ALLOWED_BLOCK_TYPES:
        raise ValueError(f"block_type must be one of {ALLOWED_BLOCK_TYPES}")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO chat_content_block (message_id, block_type, content_json, display_order)
                VALUES (%s, %s, %s, %s)
                RETURNING id
                """,
                (message_id, block_type, Json(content_json), order),
            )
            row = cur.fetchone()
            conn.commit()
            return row["id"]


def get_blocks_for_chat(chat_id: int) -> list[dict[str, Any]]:
    """Return all blocks for the chat, grouped by message, ordered by message created_at and display_order."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT b.id, b.message_id, b.block_type, b.content_json, b.display_order, b.created_at
                FROM chat_content_block b
                JOIN chat_message m ON m.id = b.message_id
                WHERE m.chat_id = %s
                ORDER BY m.created_at ASC, b.display_order ASC
                """,
                (chat_id,),
            )
            rows = cur.fetchall()
            return [dict(row) for row in rows]
