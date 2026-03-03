from fastapi import APIRouter, HTTPException, Request
from app.core.db import get_connection

router = APIRouter(prefix="/admin")

def _get_user_id_from_request(req: Request):
    auth = req.headers.get("authorization") or req.headers.get("Authorization")
    if not auth or not auth.lower().startswith("bearer "):
        return None
    token = auth.split(None, 1)[1].strip()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT user_id FROM user_token WHERE token = %s AND (expires_at IS NULL OR expires_at > NOW())", (token,))
            r = cur.fetchone()
            return r["user_id"] if r else None

def _ensure_admin(user_id: int):
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT is_admin FROM users WHERE id = %s", (user_id,))
            r = cur.fetchone()
            return bool(r and r.get("is_admin"))


@router.get("/users")
def list_users(request: Request):
    uid = _get_user_id_from_request(request)
    if not uid or not _ensure_admin(uid):
        raise HTTPException(status_code=403, detail="Admin required")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, full_name, email, phone, user_type, is_verified, is_admin, created_at FROM users ORDER BY created_at DESC")
            return {"users": cur.fetchall()}


@router.post("/users/{user_id}/block")
def block_user(user_id: int, request: Request):
    uid = _get_user_id_from_request(request)
    if not uid or not _ensure_admin(uid):
        raise HTTPException(status_code=403, detail="Admin required")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE users SET is_verified = FALSE WHERE id = %s", (user_id,))
            conn.commit()
            return {"status": "ok"}


@router.delete("/users/{user_id}")
def delete_user(user_id: int, request: Request):
    uid = _get_user_id_from_request(request)
    if not uid or not _ensure_admin(uid):
        raise HTTPException(status_code=403, detail="Admin required")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM users WHERE id = %s", (user_id,))
            conn.commit()
            return {"status": "ok"}


@router.get("/recipes")
def list_recipes(request: Request):
    uid = _get_user_id_from_request(request)
    if not uid or not _ensure_admin(uid):
        raise HTTPException(status_code=403, detail="Admin required")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, recipe_key, title, servings, created_at, updated_at FROM recipe_master ORDER BY created_at DESC")
            return {"recipes": cur.fetchall()}


@router.post("/recipes/{recipe_id}/delete")
def admin_delete_recipe(recipe_id: int, request: Request):
    uid = _get_user_id_from_request(request)
    if not uid or not _ensure_admin(uid):
        raise HTTPException(status_code=403, detail="Admin required")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM recipe_master WHERE id = %s", (recipe_id,))
            conn.commit()
            return {"status": "ok"}


@router.get("/videos")
def list_videos(request: Request):
    uid = _get_user_id_from_request(request)
    if not uid or not _ensure_admin(uid):
        raise HTTPException(status_code=403, detail="Admin required")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, user_id, recipe_id, url, title, status, created_at FROM videos ORDER BY created_at DESC")
            return {"videos": cur.fetchall()}


@router.post("/videos/{video_id}/approve")
def approve_video(video_id: int, request: Request):
    uid = _get_user_id_from_request(request)
    if not uid or not _ensure_admin(uid):
        raise HTTPException(status_code=403, detail="Admin required")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE videos SET status = 'approved' WHERE id = %s", (video_id,))
            conn.commit()
            return {"status": "ok"}


@router.post("/videos/{video_id}/reject")
def reject_video(video_id: int, request: Request):
    uid = _get_user_id_from_request(request)
    if not uid or not _ensure_admin(uid):
        raise HTTPException(status_code=403, detail="Admin required")
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("UPDATE videos SET status = 'rejected' WHERE id = %s", (video_id,))
            conn.commit()
            return {"status": "ok"}

