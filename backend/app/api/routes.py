import re
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from psycopg.types.json import Json

import logging

from app.application.chat_block_service import add_block, get_blocks_for_chat
from app.application.chat_service import add_message, create_chat, get_chat_messages, get_chat_user_id
from app.application.recipe_retriever import build_recipe_text_for_index
from app.application.recipe_service import retriever, _extract_intent_keywords
from app.core.db import get_connection
from app.services.image_generator import generate_ingredient_image, generate_recipe_image
from app.services.recipe_generator import generate_recipe
from app.services.ingredient_emojis import get_ingredient_emojis
from app.services import cache_service, recipe_persistence, ingredient_service
from app.core.config import settings
import httpx
from app.domain.ingredient import normalize_ingredient_name, normalize_ingredient_alias_key
from app.domain.nutrition import aggregate_nutrition
import json


router = APIRouter()
logger = logging.getLogger(__name__)


@router.get("/providers")
def list_providers() -> dict[str, Any]:
    """
    Return available provider modules and any provider-specific metadata (e.g., ollama models).
    """
    providers: list[dict[str, str]] = []
    # OpenAI / GPT entry (use friendly label)
    providers.append({"id": "openai", "label": settings.openai_model})
    # Include any configured ollama models as separate selectable providers
    for m in getattr(settings, "ollama_models", []):
        providers.append({"id": f"ollama:{m}", "label": m})
    # Determine default provider id. Prefer default_ollama_model when default_llm_provider is "ollama".
    default_id = None
    if getattr(settings, "default_llm_provider", "") == "ollama" and getattr(settings, "default_ollama_model", None):
        default_id = f"ollama:{settings.default_ollama_model}"
    if not default_id:
        default = settings.default_llm_provider
        default_id = default
    # Fallback to first provider if default_id still unset
    if not default_id and providers:
        default_id = providers[0]["id"]
    return {
        "providers": providers,
        "default": default_id,
        "ollama_models": settings.ollama_models,
        "default_ollama_model": settings.default_ollama_model,
    }


class ChatRequest(BaseModel):
    chat_id: int | None = None  # null when new chat
    message: str
    include_videos: bool = False


# Common typos and variants → canonical form for recipe/vector search and cache
QUERY_NORMALIZE_MAP = {
    "recipt": "recipe",
    "reciepe": "recipe",
    "recepie": "recipe",
    "receipe": "recipe",
    "recipie": "recipe",
    "recepy": "recipe",
    "recipy": "recipe",
    "vegg": "veg",
    "vegitabel": "vegetable",
    "vegtabel": "vegetable",
    "briyani": "biryani",
    "biriyani": "biryani",
    "pulav": "pulao",
    "pulao": "pulao",
}


def sanitize_user_query(raw: str) -> str:
    """Normalize user message for recipe key and vector search: fix typos, trim, lowercase for matching."""
    if not raw or not isinstance(raw, str):
        return "Sample Recipe"
    s = raw.strip()
    if not s:
        return "Sample Recipe"
    s = s.lower()
    tokens = re.split(r"\s+", s)
    fixed = [QUERY_NORMALIZE_MAP.get(t, t) for t in tokens if t]
    return " ".join(fixed) if fixed else "Sample Recipe"


def normalize_recipe_key(message: str) -> str:
    """Build stable recipe_key from normalized query for DB/vector lookup."""
    cleaned = sanitize_user_query(message)
    cleaned = re.sub(r"[^a-z0-9\s\-]", "", cleaned)
    tokens = re.split(r"\s+", cleaned)
    alias_map = {
        "veg": "vegetable",
        "veggie": "vegetable",
        "briyani": "biryani",
        "biriyani": "biryani",
        "pulav": "pulao",
    }
    normalized = [alias_map.get(token, token) for token in tokens if token]
    cleaned = "-".join(normalized)
    cleaned = re.sub(r"-+", "-", cleaned)
    return cleaned or "sample-recipe"


def _fetch_youtube_sync(title: str, limit: int = 2) -> list[dict]:
    """Sync YouTube search for recipe title. Returns list of video dicts or empty list on failure."""
    key = getattr(settings, "youtube_api_key", None)
    if not key:
        return []
    api = "https://www.googleapis.com/youtube/v3/search"
    params = {"part": "snippet", "q": title, "type": "video", "maxResults": limit, "key": key}
    try:
        with httpx.Client(timeout=10.0) as client:
            resp = client.get(api, params=params)
    except Exception:
        return []
    if resp.status_code != 200:
        return []
    data = resp.json()
    items = data.get("items", []) or []
    videos = []
    for it in items:
        id_obj = it.get("id", {})
        vid = id_obj.get("videoId") if isinstance(id_obj, dict) else None
        if not vid:
            continue
        sn = it.get("snippet", {})
        thumbnails = sn.get("thumbnails", {}) or {}
        thumb = thumbnails.get("medium", {}).get("url") or thumbnails.get("default", {}).get("url")
        videos.append({
            "title": sn.get("title"),
            "url": f"https://www.youtube.com/watch?v={vid}",
            "watchUrl": f"https://www.youtube.com/watch?v={vid}",
            "thumbnail": thumb,
            "channel": sn.get("channelTitle"),
        })
    return videos


def _get_videos_for_keyword(keyword: str, limit: int = 2) -> list[dict]:
    """Return videos for keyword: from DB if stored, else fetch from YouTube API, store in DB, then return."""
    if not keyword or not keyword.strip():
        return []
    k = keyword.strip()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT url, title, thumbnail, channel
                FROM videos
                WHERE keyword = %s
                ORDER BY created_at DESC
                LIMIT %s
                """,
                (k, limit),
            )
            rows = cur.fetchall()
    if rows:
        return [
            {
                "title": r.get("title"),
                "url": r["url"],
                "watchUrl": r["url"],
                "thumbnail": r.get("thumbnail"),
                "channel": r.get("channel"),
            }
            for r in rows
        ]
    videos = _fetch_youtube_sync(k, limit)
    if not videos:
        return []
    with get_connection() as conn:
        with conn.cursor() as cur:
            for v in videos:
                cur.execute(
                    """
                    INSERT INTO videos (keyword, url, title, thumbnail, channel, status)
                    VALUES (%s, %s, %s, %s, %s, 'approved')
                    """,
                    (k, v.get("url") or v.get("watchUrl"), v.get("title"), v.get("thumbnail"), v.get("channel")),
                )
            conn.commit()
    return videos


def _build_chat_response(chat_id: int, response_dict: dict, headers: dict, include_videos: bool = False) -> JSONResponse:
    """Insert assistant message, insert content blocks (text, recipe, video, ad, cta), return { chat_id, messages }."""
    recipe_id = response_dict.get("recipe_id")
    message_id = add_message(chat_id, "assistant", recipe_id=recipe_id, recipe_json=response_dict)
    title = response_dict.get("title") or ""

    if message_id is not None:
        try:
            add_block(message_id, "text", {"text": f"Here's your recipe for {title}!"}, 1)
            add_block(message_id, "recipe", {"recipe_id": recipe_id}, 2)
            # Only fetch videos when explicitly requested via `include_videos`.
            if include_videos:
                videos = _get_videos_for_keyword(title, 2)
                if videos:
                    add_block(message_id, "video", {"videos": videos}, 3)
            add_block(message_id, "ad", {"ad_id": 1, "title": "Sponsored"}, 4)
            add_block(message_id, "cta", {"label": "Find a chef / restaurant", "url": "/find-chef"}, 5)
        except Exception as exc:
            logger.exception("Failed to insert chat content blocks: %s", exc)

    messages = _messages_with_blocks(chat_id)
    return JSONResponse(content={"chat_id": chat_id, "messages": messages}, headers=headers)


@router.get("/health")
def health_check() -> dict:
    return {"status": "ok"}


def _messages_with_blocks(chat_id: int) -> list[dict]:
    """Build messages list with blocks for assistant messages (for GET /chat/:id and POST /chat response)."""
    rows = get_chat_messages(chat_id)
    blocks_by_message: dict[int, list] = {}
    for b in get_blocks_for_chat(chat_id):
        mid = b["message_id"]
        if mid not in blocks_by_message:
            blocks_by_message[mid] = []
        blocks_by_message[mid].append({
            "block_type": b["block_type"],
            "content_json": b["content_json"],
            "display_order": b["display_order"],
        })
    messages = []
    for row in rows:
        msg_id = row.get("id")
        if row["role"] == "user":
            messages.append({"role": "user", "content": row.get("content") or ""})
        else:
            blocks = blocks_by_message.get(msg_id, []) if msg_id else []
            messages.append({
                "role": "assistant",
                "recipe": row.get("recipe_json") or {},
                "blocks": sorted(blocks, key=lambda x: x["display_order"]),
            })
    return messages


@router.get("/chats")
def list_chats(http_request: Request):
    """List recent chats for the authenticated user. Returns up to 20 chats with chat_id and title (first user message)."""
    user_id = _get_user_from_request(http_request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT cs.id AS chat_id,
                  (SELECT content FROM chat_message WHERE chat_id = cs.id AND role = 'user' ORDER BY created_at ASC LIMIT 1) AS title
                FROM chat_session cs
                WHERE cs.user_id = %s
                ORDER BY (SELECT MAX(created_at) FROM chat_message WHERE chat_id = cs.id) DESC NULLS LAST, cs.id DESC
                LIMIT 20
                """,
                (user_id,),
            )
            rows = cur.fetchall()
    return {"chats": [{"chat_id": r["chat_id"], "title": (r["title"] or "New chat")[:80]} for r in rows]}


@router.get("/chat/{chat_id}")
def get_chat(chat_id: int, http_request: Request):
    """Get a single chat by id (messages with blocks). Auth required; chat must belong to user."""
    user_id = _get_user_from_request(http_request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    owner = get_chat_user_id(chat_id)
    if owner is None or owner != user_id:
        raise HTTPException(status_code=404, detail="Chat not found")
    messages = _messages_with_blocks(chat_id)
    return {"chat_id": chat_id, "messages": messages}


@router.post("/chat")
def chat(request: ChatRequest, http_request: Request, module: str | None = None) -> dict:
    try:
        return _chat_impl(request, http_request, module)
    except HTTPException:
        raise
    except Exception as exc:
        logger.exception("[CHAT] uncaught error: %s", exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc


def _chat_impl(request: ChatRequest, http_request: Request, module: str | None = None) -> dict:
    logger.info("[CHAT] request body: chat_id=%s message=%r", getattr(request, "chat_id", None), (request.message or "")[:80])

    # Normalize user query so cache + vector search match (fix typos like "recipt" -> "recipe")
    raw_message = (request.message or "").strip()
    title = sanitize_user_query(raw_message or "Sample Recipe")
    recipe_key = normalize_recipe_key(title)
    logger.info("[CHAT] normalized title=%r recipe_key=%r", title, recipe_key)

    # Authenticate request using helper (keeps DB access out of this function)
    user_id = _get_user_from_request(http_request)
    if not user_id:
        logger.warning("[CHAT] auth failed: no user_id")
        raise HTTPException(status_code=401, detail="Authentication required")
    logger.info("[CHAT] user_id=%s", user_id)

    # If chat_id is missing or null → auto-create a session (ChatGPT-style)
    chat_id = getattr(request, "chat_id", None)
    if chat_id is None:
        try:
            chat_id = create_chat(user_id)
            logger.info("[CHAT] created new session chat_id=%s", chat_id)
        except Exception as exc:
            logger.exception("[CHAT] create_chat failed: %s", exc)
            raise HTTPException(status_code=500, detail="Failed to create chat session") from exc
    else:
        owner = get_chat_user_id(chat_id)
        if owner is None or owner != user_id:
            logger.warning("[CHAT] chat_id=%s not owned by user_id=%s (owner=%s)", chat_id, user_id, owner)
            raise HTTPException(status_code=404, detail="Chat session not found")
        logger.info("[CHAT] using existing chat_id=%s", chat_id)

    try:
        add_message(chat_id, "user", content=raw_message or title)
        logger.info("[CHAT] user message inserted for chat_id=%s", chat_id)
    except Exception as exc:
        logger.exception("[CHAT] add_message(user) failed: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to save message") from exc

    # Orchestrate via service layer (no direct SQL/cursor usage here)
    try:
        # Try cache first (inserts search log internally)
        cached = cache_service.get_cached_recipe(recipe_key, user_id)
        if cached:
            logger.info("[CHAT] cache HIT recipe_key=%s recipe_id=%s", recipe_key, cached.get("recipe_id"))
            return _build_chat_response(chat_id, cached, {"x-cache-hit": "true"}, include_videos=request.include_videos)

        logger.info("[CHAT] cache MISS recipe_key=%s calling generate_recipe(module=%s)", recipe_key, module)
        generated = None
        try:
            generated = generate_recipe(title, provider=module)
            logger.info("[CHAT] generate_recipe returned title=%r", (generated.get("title") or "")[:50])
        except Exception as exc:
            logger.exception("[CHAT] generate_recipe FAILED: %s", exc)
            # Insert an assistant error message via service call
            try:
                assistant_message_id = add_message(chat_id, "assistant", content="Sorry, I couldn't generate that recipe. Please try rephrasing.")
                try:
                    add_block(
                        assistant_message_id,
                        "text",
                        {"text": "⚠️ Recipe generation failed. Try simplifying your request."},
                        1,
                    )
                except Exception:
                    logger.exception("[CHAT] failed to insert error block for assistant message")
            except Exception:
                logger.exception("[CHAT] failed to persist assistant error message after generation failure")
            messages = _messages_with_blocks(chat_id)
            return JSONResponse(content={"chat_id": chat_id, "messages": messages})

        # Normalize generated fields
        steps = generated.get("steps") or []
        if not isinstance(steps, list):
            steps = []
        servings = generated.get("servings")
        if not isinstance(servings, int):
            servings = 2

        # Persist recipe + ingredients (service handles transactions)
        recipe_id = recipe_persistence.save_generated_recipe(recipe_key, generated, generated.get("title") or title, servings)
        logger.info("Stored recipe %s as id=%s", recipe_key, recipe_id)

        # Index recipe for semantic retrieval (best-effort)
        try:
            intent_tags = list(_extract_intent_keywords(title))
            recipe_text = build_recipe_text_for_index(generated)
            retriever.index_recipe(recipe_id, recipe_text, intent_tags=intent_tags)
        except Exception:
            pass

        # Generate recipe hero image asynchronously (best-effort) and update via service
        try:
            recipe_image_path = generate_recipe_image(generated.get("title") or title)
            if recipe_image_path:
                recipe_persistence.update_recipe_image(recipe_id, recipe_image_path)
                logger.info("Stored recipe image for %s -> %s", recipe_key, recipe_image_path)
        except Exception as exc:
            logger.exception("Recipe image generation failed for %s: %s", recipe_key, exc)

        # Fetch ingredients + nutrition via ingredient service
        resp_ingredients, nutrition_total = ingredient_service.get_recipe_ingredients(recipe_id)

        # Re-fetch stored recipe row via persistence service
        recipe_row = recipe_persistence.get_recipe_by_id(recipe_id) or {}

        response_dict = {
            "recipe_key": recipe_key,
            "recipe_id": recipe_id,
            "title": recipe_row.get("title") or generated.get("title") or title,
            "servings": recipe_row.get("servings") or servings,
            "steps": recipe_row.get("steps_json") or steps,
            "ingredients": resp_ingredients,
            "nutrition_total": nutrition_total,
            "cached": False,
            "recipe_image_url": recipe_row.get("image_path") or "",
        }
        master_json = recipe_row.get("recipe_json") or {}
        if isinstance(master_json, dict):
            for k in ("meta", "nutrition", "tags", "ai_context"):
                if k in master_json:
                    response_dict[k] = master_json.get(k)

        logger.info("[CHAT] returning generated recipe chat_id=%s recipe_id=%s", chat_id, recipe_id)
        return _build_chat_response(chat_id, response_dict, {"x-llm-generation": "true"}, include_videos=request.include_videos)
    except Exception as exc:
        logger.exception("[CHAT] unexpected error during chat processing: %s", exc)
        try:
            assistant_message_id = add_message(chat_id, "assistant", content="Sorry, something went wrong while processing your request. Please try again.")
            try:
                add_block(
                    assistant_message_id,
                    "text",
                    {"text": "⚠️ An internal error occurred while processing your request. Please try again."},
                    1,
                )
            except Exception:
                logger.exception("[CHAT] failed to insert error block after unexpected failure")
        except Exception:
            logger.exception("[CHAT] also failed to persist assistant error message after unexpected failure")
        messages = _messages_with_blocks(chat_id)
        return JSONResponse(content={"chat_id": chat_id, "messages": messages})


@router.get("/youtube")
async def youtube_lookup(title: str, limit: int = 2):
    """
    Async lookup YouTube videos for a given title. Returns up to `limit` video metadata.
    Uses YOUTUBE_API_KEY from settings.youtube_api_key.
    """
    key = settings.youtube_api_key
    if not key:
        raise HTTPException(status_code=400, detail="YouTube API key not configured")

    api = "https://www.googleapis.com/youtube/v3/search"
    params = {
        "part": "snippet",
        "q": title,
        "type": "video",
        "maxResults": int(limit),
        "key": key,
    }
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(api, params=params)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"YouTube request failed: {exc}") from exc
    if resp.status_code != 200:
        raise HTTPException(status_code=502, detail=f"YouTube API error: {resp.status_code}")
    data = resp.json()
    items = data.get("items", []) or []
    videos = []
    for it in items:
        vid = None
        id_obj = it.get("id", {})
        if isinstance(id_obj, dict):
            vid = id_obj.get("videoId")
        if not vid:
            continue
        sn = it.get("snippet", {})
        thumbnails = sn.get("thumbnails", {}) or {}
        thumb = thumbnails.get("medium", {}).get("url") or thumbnails.get("default", {}).get("url")
        videos.append(
            {
                "title": sn.get("title"),
                "url": f"https://www.youtube.com/watch?v={vid}",
                "watchUrl": f"https://www.youtube.com/watch?v={vid}",
                "thumbnail": thumb,
                "channel": sn.get("channelTitle"),
            }
        )
    return videos


def _get_user_from_request(req: Request) -> int | None:
    auth_header = req.headers.get("authorization") or req.headers.get("Authorization")
    if not auth_header or not auth_header.lower().startswith("bearer "):
        return None
    token = auth_header.split(None, 1)[1].strip()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id FROM user_token WHERE token = %s AND (expires_at IS NULL OR expires_at > NOW())", (token,))
            r = cur.fetchone()
            return r["user_id"] if r else None


@router.get("/recipes/{recipe_key}/steps/{step_index}/reactions")
def get_step_reactions(recipe_key: str, step_index: int):
    """Return aggregated like/dislike counts for a given recipe step."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM recipe_master WHERE recipe_key = %s", (recipe_key,))
            r = cur.fetchone()
            if not r:
                raise HTTPException(status_code=404, detail="Recipe not found")
            recipe_id = r["id"]
            cur.execute("SELECT likes, dislikes FROM step_reaction_count WHERE recipe_id = %s AND step_index = %s", (recipe_id, step_index))
            row = cur.fetchone()
            if not row:
                return {"likes": 0, "dislikes": 0}
            return {"likes": row["likes"], "dislikes": row["dislikes"]}


@router.post("/recipes/{recipe_key}/steps/{step_index}/react")
async def react_step(recipe_key: str, step_index: int, request: Request):
    # Read JSON body manually to avoid FastAPI body parsing issues on some clients
    try:
        payload = await request.json()
    except Exception:
        payload = {}
    # If body parsing failed, try raw body fallback
    if not payload:
        try:
            raw = await request.body()
            if raw:
                payload = json.loads(raw.decode('utf-8'))
        except Exception:
            payload = {}
    """
    React to a recipe step. Payload: { action: 'like' | 'dislike' }.
    Auth required.
    """
    action = (payload.get("action") or "").lower()
    if not action:
        action = (request.query_params.get("action") or "").lower()
    if action not in ("like", "dislike"):
        raise HTTPException(status_code=400, detail="Invalid action")
    user_id = _get_user_from_request(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM recipe_master WHERE recipe_key = %s", (recipe_key,))
            r = cur.fetchone()
            if not r:
                raise HTTPException(status_code=404, detail="Recipe not found")
            recipe_id = r["id"]
            try:
                # insert or update user's reaction
                cur.execute(
                    """
                    INSERT INTO step_reaction_user (user_id, recipe_id, step_index, reaction)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (user_id, recipe_id, step_index) DO UPDATE
                      SET reaction = EXCLUDED.reaction, created_at = NOW()
                    """,
                    (user_id, recipe_id, step_index, action),
                )
            except Exception:
                # older psycopg versions might reject ON CONFLICT if constraint absent; fallback to upsert-like logic
                try:
                    cur.execute("SELECT id, reaction FROM step_reaction_user WHERE user_id = %s AND recipe_id = %s AND step_index = %s", (user_id, recipe_id, step_index))
                    existing = cur.fetchone()
                    if existing:
                        cur.execute("UPDATE step_reaction_user SET reaction = %s, created_at = NOW() WHERE id = %s", (action, existing["id"]))
                    else:
                        cur.execute("INSERT INTO step_reaction_user (user_id, recipe_id, step_index, reaction) VALUES (%s, %s, %s, %s)", (user_id, recipe_id, step_index, action))
                except Exception:
                    conn.rollback()
                    raise

            # recompute counts and update aggregated table
            cur.execute("SELECT COUNT(*) FROM step_reaction_user WHERE recipe_id = %s AND step_index = %s AND reaction = 'like'", (recipe_id, step_index))
            likes = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM step_reaction_user WHERE recipe_id = %s AND step_index = %s AND reaction = 'dislike'", (recipe_id, step_index))
            dislikes = cur.fetchone()[0]
            cur.execute("SELECT 1 FROM step_reaction_count WHERE recipe_id = %s AND step_index = %s", (recipe_id, step_index))
            if cur.fetchone():
                cur.execute("UPDATE step_reaction_count SET likes = %s, dislikes = %s WHERE recipe_id = %s AND step_index = %s", (likes, dislikes, recipe_id, step_index))
            else:
                cur.execute("INSERT INTO step_reaction_count (recipe_id, step_index, likes, dislikes) VALUES (%s, %s, %s, %s)", (recipe_id, step_index, likes, dislikes))
            conn.commit()
            return {"likes": likes, "dislikes": dislikes}


@router.get("/recipes/{recipe_key}/reactions")
def get_recipe_reactions(recipe_key: str):
    """Return aggregated like/dislike counts for a recipe."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM recipe_master WHERE recipe_key = %s", (recipe_key,))
            r = cur.fetchone()
            if not r:
                raise HTTPException(status_code=404, detail="Recipe not found")
            recipe_id = r["id"]
            cur.execute("SELECT likes, dislikes FROM recipe_reaction_count WHERE recipe_id = %s", (recipe_id,))
            row = cur.fetchone()
            if not row:
                return {"likes": 0, "dislikes": 0}
            return {"likes": row["likes"], "dislikes": row["dislikes"]}


@router.post("/recipes/{recipe_key}/react")
def react_recipe(recipe_key: str, request: Request):
    """
    React to a recipe as a whole. Body: { action: 'like'|'dislike' }.
    Auth required.
    """
    try:
        payload = request.json() if hasattr(request, "json") else {}
    except Exception:
        payload = {}
    # For sync call paths, also try reading body
    try:
        if not payload:
            raw = request.body()
            if raw:
                payload = json.loads(raw.decode('utf-8'))
    except Exception:
        payload = {}
    action = (payload.get("action") or "").lower() if isinstance(payload, dict) else ""
    if not action:
        action = (request.query_params.get("action") or "").lower()
    if action not in ("like", "dislike"):
        raise HTTPException(status_code=400, detail="Invalid action")
    user_id = _get_user_from_request(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM recipe_master WHERE recipe_key = %s", (recipe_key,))
            r = cur.fetchone()
            if not r:
                raise HTTPException(status_code=404, detail="Recipe not found")
            recipe_id = r["id"]
            try:
                cur.execute(
                    """
                    INSERT INTO recipe_reaction_user (user_id, recipe_id, reaction)
                    VALUES (%s, %s, %s)
                    ON CONFLICT (user_id, recipe_id) DO UPDATE
                      SET reaction = EXCLUDED.reaction, created_at = NOW()
                    """,
                    (user_id, recipe_id, action),
                )
            except Exception:
                # fallback upsert
                cur.execute("SELECT id FROM recipe_reaction_user WHERE user_id = %s AND recipe_id = %s", (user_id, recipe_id))
                ex = cur.fetchone()
                if ex:
                    cur.execute("UPDATE recipe_reaction_user SET reaction = %s, created_at = NOW() WHERE id = %s", (action, ex["id"]))
                else:
                    cur.execute("INSERT INTO recipe_reaction_user (user_id, recipe_id, reaction) VALUES (%s, %s, %s)", (user_id, recipe_id, action))

            # recompute aggregated counts
            cur.execute("SELECT COUNT(*) FROM recipe_reaction_user WHERE recipe_id = %s AND reaction = 'like'", (recipe_id,))
            likes = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM recipe_reaction_user WHERE recipe_id = %s AND reaction = 'dislike'", (recipe_id,))
            dislikes = cur.fetchone()[0]
            cur.execute("SELECT 1 FROM recipe_reaction_count WHERE recipe_id = %s", (recipe_id,))
            if cur.fetchone():
                cur.execute("UPDATE recipe_reaction_count SET likes = %s, dislikes = %s WHERE recipe_id = %s", (likes, dislikes, recipe_id))
            else:
                cur.execute("INSERT INTO recipe_reaction_count (recipe_id, likes, dislikes) VALUES (%s, %s, %s)", (recipe_id, likes, dislikes))
            conn.commit()
            return {"likes": likes, "dislikes": dislikes}



@router.post("/youtube/save")
def youtube_save(request: Request, payload: dict):
    """
    Save a YouTube video URL linked to a recipe. Auth required.
    Payload: { url, title?, description?, recipe_key? }
    """
    user_id = _get_user_from_request(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")

    url = payload.get("url")
    if not url:
        raise HTTPException(status_code=400, detail="Missing url")
    title = payload.get("title")
    description = payload.get("description")
    recipe_key = payload.get("recipe_key")
    recipe_id = None
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                if recipe_key:
                    cur.execute("SELECT id FROM recipe_master WHERE recipe_key = %s", (recipe_key,))
                    r = cur.fetchone()
                    recipe_id = r["id"] if r else None
                # delegate to videos service
                from app.videos.service import create_video as create_vid
                vid = create_vid(user_id, url, title, description, recipe_id)
                return {"status": "ok", "video_id": vid}
    except Exception as exc:
        logger.exception("Failed to save youtube video: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to save video") from exc


@router.get("/user/videos")
def list_user_videos(request: Request):
    """
    List videos submitted by the authenticated user.
    Returns [{ id, url, title, thumbnail, recipe_key }]
    """
    user_id = _get_user_from_request(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                from app.videos.service import list_user_videos as luv
                return luv(user_id, limit=100)
    except Exception as exc:
        logger.exception("Failed to list user videos: %s", exc)
        raise HTTPException(status_code=500, detail="Failed to list videos") from exc


@router.post("/recipes/{recipe_key}/like")
def like_recipe(recipe_key: str, request: Request):
    user_id = _get_user_from_request(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM recipe_master WHERE recipe_key = %s", (recipe_key,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Recipe not found")
            recipe_id = row["id"]
            cur.execute("INSERT INTO likes (user_id, recipe_id) VALUES (%s, %s) ON CONFLICT (user_id, recipe_id) DO NOTHING", (user_id, recipe_id))
            conn.commit()
            return {"status": "ok", "liked": True}


@router.delete("/recipes/{recipe_key}/like")
def unlike_recipe(recipe_key: str, request: Request):
    user_id = _get_user_from_request(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM recipe_master WHERE recipe_key = %s", (recipe_key,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Recipe not found")
            recipe_id = row["id"]
            cur.execute("DELETE FROM likes WHERE user_id = %s AND recipe_id = %s", (user_id, recipe_id))
            conn.commit()
            return {"status": "ok", "liked": False}


@router.post("/recipes/{recipe_key}/bookmark")
def bookmark_recipe(recipe_key: str, request: Request):
    user_id = _get_user_from_request(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM recipe_master WHERE recipe_key = %s", (recipe_key,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Recipe not found")
            recipe_id = row["id"]
            cur.execute("INSERT INTO bookmarks (user_id, recipe_id) VALUES (%s, %s) ON CONFLICT (user_id, recipe_id) DO NOTHING", (user_id, recipe_id))
            conn.commit()
            return {"status": "ok", "bookmarked": True}


@router.delete("/recipes/{recipe_key}/bookmark")
def unbookmark_recipe(recipe_key: str, request: Request):
    user_id = _get_user_from_request(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id FROM recipe_master WHERE recipe_key = %s", (recipe_key,))
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="Recipe not found")
            recipe_id = row["id"]
            cur.execute("DELETE FROM bookmarks WHERE user_id = %s AND recipe_id = %s", (user_id, recipe_id))
            conn.commit()
            return {"status": "ok", "bookmarked": False}


@router.post("/videos")
def submit_video(request: Request, payload: dict):
    """
    Submit a video URL with metadata. Expected payload: { url, title?, description?, keywords?, recipe_key? }
    """
    user_id = _get_user_from_request(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")
    url = payload.get("url")
    if not url:
        raise HTTPException(status_code=400, detail="Missing url")
    title = payload.get("title")
    description = payload.get("description")
    keywords = payload.get("keywords")
    recipe_id = None
    recipe_key = payload.get("recipe_key")
    with get_connection() as conn:
        with conn.cursor() as cur:
            if recipe_key:
                cur.execute("SELECT id FROM recipe_master WHERE recipe_key = %s", (recipe_key,))
                r = cur.fetchone()
                recipe_id = r["id"] if r else None
            cur.execute(
                """
                INSERT INTO videos (user_id, recipe_id, url, title, description, keywords, status)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (user_id, recipe_id, url, title, description, keywords, "pending"),
            )
            vid = cur.fetchone()["id"]
            conn.commit()
            return {"status": "ok", "video_id": vid, "status": "pending"}
