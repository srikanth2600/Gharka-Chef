from datetime import datetime, timedelta
import logging
import random
import uuid
import smtplib
from email.message import EmailMessage
from typing import Optional

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, EmailStr

from app.core.db import get_connection
import psycopg
from app.core.config import settings
from psycopg.types.json import Json

router = APIRouter(prefix="/auth")
logger = logging.getLogger(__name__)


class RegisterRequest(BaseModel):
    full_name: str
    email: EmailStr
    phone: str | None = None
    user_type: str | None = None


class OTPRequest(BaseModel):
    email: EmailStr
    purpose: str | None = "login"


class VerifyOTPRequest(BaseModel):
    email: EmailStr
    code: str


def _generate_code() -> str:
    return f"{random.randint(100000, 999999)}"


def _send_otp_via_email_or_log(phone: str | None, code: str, purpose: str, email: Optional[str] = None) -> None:
    """
    Send OTP via email when an email address is available and SMTP is configured.
    Falls back to logging the OTP (useful for development).
    """
    msg_text = f"Your Gharka Chef OTP for {purpose} is: {code}\nThis code expires in 10 minutes."

    # Try sending email if configured and an email address was provided
    if email and settings.smtp_enable and settings.smtp_host:
        try:
            msg = EmailMessage()
            msg["From"] = settings.smtp_from
            msg["To"] = email
            msg["Subject"] = "Gharka Chef OTP"
            msg.set_content(msg_text)

            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=10) as smtp:
                if settings.smtp_use_tls:
                    smtp.starttls()
                if settings.smtp_user and settings.smtp_password:
                    smtp.login(settings.smtp_user, settings.smtp_password)
                smtp.send_message(msg)
            logger.info("Sent OTP email for %s to %s", purpose, email)
            return
        except Exception:
            logger.exception("Failed to send OTP email to %s; falling back to log", email)

    # Fallback logging for development or when email not available
    logger.info("OTP for %s to %s (email=%s): %s", purpose, phone, email, code)


@router.post("/register")
def register(req: RegisterRequest):
    with get_connection() as conn:
        with conn.cursor() as cur:
            # Create or update user record (phone unique but email is primary)
            cur.execute(
                """
                INSERT INTO users (full_name, email, phone, user_type)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (phone) DO UPDATE
                  SET full_name = EXCLUDED.full_name,
                      email = EXCLUDED.email,
                      user_type = EXCLUDED.user_type
                RETURNING id, phone, email
                """,
                (req.full_name, req.email, req.phone, req.user_type),
            )
            row = cur.fetchone()
            user_id = row["id"]
            phone = row["phone"]
            email = row.get("email")

            # create otp (email-based)
            code = _generate_code()
            expires = datetime.utcnow() + timedelta(minutes=10)
            try:
                cur.execute(
                    """
                    INSERT INTO otp_code (user_id, phone, email, code, purpose, expires_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (user_id, phone, email, code, "registration", expires),
                )
            except psycopg.errors.UndefinedColumn:
                # Older schema: otp_code has no email column — roll back and fall back to insert without email
                logger.warning("otp_code.email column missing; falling back to legacy insert")
                conn.rollback()
                cur.execute(
                    """
                    INSERT INTO otp_code (user_id, phone, code, purpose, expires_at)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (user_id, phone, code, "registration", expires),
                )
            conn.commit()
            _send_otp_via_email_or_log(phone, code, "registration", email=email)
            resp = {"status": "ok", "email": email}
            if settings.dev_return_otp_in_response:
                resp["otp"] = code
            return resp


@router.post("/request-otp")
def request_otp(req: OTPRequest):
    with get_connection() as conn:
        with conn.cursor() as cur:
            # find user by email (optional)
            cur.execute("SELECT id FROM users WHERE email = %s", (req.email,))
            row = cur.fetchone()
            user_id = row["id"] if row else None
            email = req.email
            code = _generate_code()
            expires = datetime.utcnow() + timedelta(minutes=10)
            try:
                cur.execute(
                    """
                    INSERT INTO otp_code (user_id, phone, email, code, purpose, expires_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (user_id, None, req.email, code, req.purpose or "login", expires),
                )
            except psycopg.errors.UndefinedColumn:
                logger.warning("otp_code.email column missing; falling back to legacy insert")
                conn.rollback()
                cur.execute(
                    """
                    INSERT INTO otp_code (user_id, phone, code, purpose, expires_at)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (user_id, None, code, req.purpose or "login", expires),
                )
            conn.commit()
            _send_otp_via_email_or_log(None, code, req.purpose or "login", email=email)
            resp = {"status": "ok"}
            if settings.dev_return_otp_in_response:
                resp["otp"] = code
            return resp


@router.post("/verify-otp")
def verify_otp(req: VerifyOTPRequest):
    with get_connection() as conn:
        with conn.cursor() as cur:
            try:
                cur.execute(
                    """
                    SELECT id, user_id, code, used, expires_at
                    FROM otp_code
                    WHERE email = %s AND code = %s AND used = FALSE
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (req.email, req.code),
                )
            except psycopg.errors.UndefinedColumn:
                # Older schema: no email column — roll back and fall back to searching by code only (dev fallback)
                logger.warning("otp_code.email column missing; falling back to code-only lookup")
                conn.rollback()
                cur.execute(
                    """
                    SELECT id, user_id, code, used, expires_at
                    FROM otp_code
                    WHERE code = %s AND used = FALSE
                    ORDER BY created_at DESC
                    LIMIT 1
                    """,
                    (req.code,),
                )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=400, detail="Invalid code")
            if row["expires_at"] < datetime.utcnow():
                raise HTTPException(status_code=400, detail="Code expired")

            # mark used
            cur.execute("UPDATE otp_code SET used = TRUE WHERE id = %s", (row["id"],))

            user_id = row["user_id"]
            if not user_id:
                # create a user record for this email (anonymous)
                cur.execute(
                    """
                    INSERT INTO users (full_name, email)
                    VALUES (%s, %s)
                    RETURNING id
                    """,
                    ("", req.email),
                )
                user_id = cur.fetchone()["id"]

            # mark user verified
            cur.execute("UPDATE users SET is_verified = TRUE WHERE id = %s", (user_id,))

            # create token
            token = str(uuid.uuid4())
            expires = datetime.utcnow() + timedelta(days=7)
            cur.execute(
                """
                INSERT INTO user_token (token, user_id, expires_at)
                VALUES (%s, %s, %s)
                """,
                (token, user_id, expires),
            )
            conn.commit()
            return {"status": "ok", "token": token, "user_id": user_id}


@router.get("/me")
def me(request: Request):
    """Return authenticated user's profile based on Bearer token."""
    auth = request.headers.get("authorization") or request.headers.get("Authorization")
    if not auth or not auth.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Unauthorized")
    token = auth.split(None, 1)[1].strip()
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT u.id, u.full_name, u.email, u.phone, u.user_type, u.is_verified, ut.expires_at
                FROM user_token ut
                JOIN users u ON u.id = ut.user_id
                WHERE ut.token = %s AND (ut.expires_at IS NULL OR ut.expires_at > NOW())
                """,
                (token,),
            )
            row = cur.fetchone()
            if not row:
                raise HTTPException(status_code=401, detail="Invalid or expired token")
            return {
                "id": row["id"],
                "full_name": row["full_name"],
                "email": row["email"],
                "phone": row["phone"],
                "user_type": row["user_type"],
                "is_verified": row["is_verified"],
            }


@router.post("/dev-setup")
def dev_setup(email: EmailStr | None = None):
    """
    Dev helper: create a test user, return a token, and insert a sample recipe (veg biryani).
    Enabled only when DEV_RETURN_OTP_IN_RESPONSE is true.
    """
    if not settings.dev_return_otp_in_response:
        raise HTTPException(status_code=403, detail="Dev setup disabled")

    test_email = email or "dev+test@local"
    with get_connection() as conn:
        with conn.cursor() as cur:
            # create or get user
            cur.execute(
                """
                INSERT INTO users (full_name, email, phone, user_type, is_verified)
                VALUES (%s, %s, %s, %s, TRUE)
                ON CONFLICT (email) DO UPDATE
                  SET full_name = EXCLUDED.full_name
                RETURNING id
                """,
                ("Dev User", test_email, None, "Developer"),
            )
            user_id = cur.fetchone()["id"]

            # create token
            token = str(uuid.uuid4())
            expires = datetime.utcnow() + timedelta(days=30)
            cur.execute(
                """
                INSERT INTO user_token (token, user_id, expires_at)
                VALUES (%s, %s, %s)
                ON CONFLICT (token) DO NOTHING
                """,
                (token, user_id, expires),
            )

            # insert sample recipe (veg-biryani)
            recipe_key = "vegetable-biryani"
            steps = [
                "Rinse and soak basmati rice for 30 minutes.",
                "Sauté onions, tomatoes and spices. Add mixed vegetables and cook until tender.",
                "Layer rice and vegetables, add water, and cook on low heat until rice is done.",
            ]
            ingredients = [
                {"name": "basmati rice", "quantity": "2", "unit": "cups"},
                {"name": "onion", "quantity": "1", "unit": "large"},
                {"name": "tomato", "quantity": "2", "unit": "medium"},
                {"name": "mixed vegetables", "quantity": "2", "unit": "cups"},
            ]
            cur.execute(
                """
                INSERT INTO recipe_master (recipe_key, title, steps_json, servings)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (recipe_key) DO UPDATE
                  SET title = EXCLUDED.title,
                      steps_json = COALESCE(recipe_master.steps_json, EXCLUDED.steps_json),
                      servings = EXCLUDED.servings,
                      updated_at = NOW()
                RETURNING id
                """,
                (recipe_key, "Vegetable Biryani (Dev Sample)", Json(steps), 4),
            )
            recipe_id = cur.fetchone()["id"]

            # ensure ingredients exist and map them
            for item in ingredients:
                name = item["name"]
                cur.execute("SELECT id FROM ingredient_master WHERE name = %s", (name,))
                row = cur.fetchone()
                if row:
                    ingredient_id = row["id"]
                else:
                    cur.execute(
                        "INSERT INTO ingredient_master (name, category, image_path, nutrition_json) VALUES (%s, %s, %s, %s) RETURNING id",
                        (name, None, "", Json({})),
                    )
                    ingredient_id = cur.fetchone()["id"]

                # upsert map (avoid duplicates)
                cur.execute(
                    """
                    INSERT INTO recipe_ingredient_map (recipe_id, ingredient_id, quantity, unit)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (recipe_id, ingredient_id) DO NOTHING
                    """,
                    (recipe_id, ingredient_id, item.get("quantity", ""), item.get("unit", "")),
                )

            conn.commit()
    return {"status": "ok", "token": token, "user_id": user_id, "recipe_key": recipe_key}
