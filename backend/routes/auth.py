from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
import hashlib
import logging
import os
import re
import secrets
import smtplib
import threading
from typing import Optional
from urllib.parse import quote

import bcrypt
from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from database import get_db
from services.rbac_service import (
    ADMIN_SCOPE,
    DENY_SCOPE,
    ensure_rbac_schema,
    list_sellers,
    record_audit,
    set_database_scope,
)
from services.cache import clear_cache


router = APIRouter(prefix="/auth", tags=["auth"])

SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_urlsafe(32)
if not os.getenv("SECRET_KEY"):
    logging.warning("SECRET_KEY is not set; using a temporary process secret. Users must log in again after restart.")
ALGORITHM = "HS256"
EXPIRE_DAYS = 30
bearer_scheme = HTTPBearer(auto_error=True)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
VALID_ROLES = {"admin", "lead", "user"}
VALID_APPROVAL_STATUSES = {"pending", "approved"}
_users_schema_ready = set()
_users_schema_lock = threading.Lock()
PASSWORD_RESET_TOKEN_MINUTES = int(os.getenv("PASSWORD_RESET_TOKEN_MINUTES", "30"))
PASSWORD_RESET_MESSAGE = "Nếu email tồn tại, hướng dẫn đặt lại mật khẩu đã được gửi."


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())


def _hash_reset_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _utc_now_naive() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _normalize_db_datetime(value) -> datetime:
    if isinstance(value, str):
        value = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if getattr(value, "tzinfo", None):
        return value.astimezone(timezone.utc).replace(tzinfo=None)
    return value


def _build_reset_url(token: str) -> str:
    base_url = os.getenv("FRONTEND_BASE_URL", "http://127.0.0.1:5173").rstrip("/")
    return f"{base_url}/?reset_token={quote(token)}"


def _allow_dev_reset_token() -> bool:
    setting = os.getenv("PASSWORD_RESET_SHOW_TOKEN")
    if setting is not None:
        return setting.strip().lower() in {"1", "true", "yes", "on"}
    app_env = (os.getenv("APP_ENV") or os.getenv("ENVIRONMENT") or "local").strip().lower()
    return not os.getenv("SMTP_HOST") and app_env not in {"prod", "production"}


def _send_password_reset_email(email: str, full_name: str, reset_url: str) -> bool:
    smtp_host = os.getenv("SMTP_HOST")
    if not smtp_host:
        return False

    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER")
    smtp_password = os.getenv("SMTP_PASSWORD")
    smtp_from = os.getenv("SMTP_FROM") or smtp_user
    smtp_tls = os.getenv("SMTP_TLS", "true").strip().lower() not in {"0", "false", "no", "off"}

    if not smtp_from:
        logging.warning("SMTP_FROM or SMTP_USER is required to send password reset email.")
        return False

    message = EmailMessage()
    message["Subject"] = "Đặt lại mật khẩu ORCAS"
    message["From"] = smtp_from
    message["To"] = email
    display_name = full_name or "bạn"
    message.set_content(
        "\n".join([
            f"Chào {display_name},",
            "",
            "Bạn vừa yêu cầu đặt lại mật khẩu ORCAS.",
            f"Mở link này để đặt mật khẩu mới: {reset_url}",
            "",
            f"Link có hiệu lực trong {PASSWORD_RESET_TOKEN_MINUTES} phút.",
            "Nếu bạn không yêu cầu thao tác này, hãy bỏ qua email này.",
        ])
    )

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as smtp:
            if smtp_tls:
                smtp.starttls()
            if smtp_user and smtp_password:
                smtp.login(smtp_user, smtp_password)
            smtp.send_message(message)
        return True
    except Exception:
        logging.exception("Failed to send password reset email.")
        return False


def _validate_role(role: str) -> str:
    role = (role or "user").strip().lower()
    if role not in VALID_ROLES:
        raise HTTPException(status_code=400, detail="Role không hợp lệ")
    return role


def _validate_approval_status(approval_status: str) -> str:
    approval_status = (approval_status or "approved").strip().lower()
    if approval_status not in VALID_APPROVAL_STATUSES:
        raise HTTPException(status_code=400, detail="Trạng thái duyệt không hợp lệ")
    return approval_status


def _validate_user_fields(full_name: str, username: str, email: str):
    full_name = (full_name or "").strip()
    username = (username or "").strip()
    email = (email or "").strip().lower()
    if not full_name or not username or not email:
        raise HTTPException(status_code=400, detail="Họ tên, username và email là bắt buộc")
    if len(full_name) > 100:
        raise HTTPException(status_code=400, detail="Họ tên phải từ 100 ký tự trở xuống")
    if len(username) > 50:
        raise HTTPException(status_code=400, detail="Username phải từ 50 ký tự trở xuống")
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Email không hợp lệ")
    return full_name, username, email


def _validate_seller_name(seller_name: Optional[str]) -> Optional[str]:
    seller_name = (seller_name or "").strip()
    if len(seller_name) > 100:
        raise HTTPException(status_code=400, detail="Seller name phải từ 100 ký tự trở xuống")
    return seller_name or None


def _validate_account_seller_assignment(
    db: Session,
    role: str,
    seller_name: Optional[str],
    approval_status: str,
    create_missing: bool = False,
) -> Optional[str]:
    seller_name = _validate_seller_name(seller_name)
    if role == "lead":
        if seller_name:
            raise HTTPException(status_code=400, detail="Lead accounts cannot be assigned to a seller")
        return None
    if role == "user" and approval_status == "approved" and not seller_name:
        raise HTTPException(status_code=400, detail="Approved seller accounts must be assigned to a seller")
    if seller_name:
        ensure_rbac_schema(db)
        if create_missing:
            db.execute(
                text("""
                    INSERT INTO sellers (seller_name, updated_at)
                    VALUES (:seller_name, NOW())
                    ON CONFLICT (seller_name) DO UPDATE SET updated_at = EXCLUDED.updated_at
                """),
                {"seller_name": seller_name},
            )
            return seller_name
        seller_exists = db.execute(
            text("SELECT 1 FROM sellers WHERE seller_name = :seller_name"),
            {"seller_name": seller_name},
        ).fetchone()
        if not seller_exists:
            raise HTTPException(status_code=400, detail="Seller does not exist")
    return seller_name


def _get_user_by_username(db: Session, username: str):
    return db.execute(
        text("""
            SELECT id, full_name, username, email, role, seller_name, approval_status, password_hash, created_at, updated_at
            FROM users
            WHERE username = :username
        """),
        {"username": username},
    ).fetchone()


def _get_user_by_id(db: Session, user_id: int):
    return db.execute(
        text("""
            SELECT id, full_name, username, email, role, seller_name, approval_status, password_hash, created_at, updated_at
            FROM users
            WHERE id = :id
        """),
        {"id": user_id},
    ).fetchone()


def _serialize_user(user, current_user_id=None):
    return {
        "id": user.id,
        "full_name": user.full_name,
        "username": user.username,
        "email": user.email,
        "role": getattr(user, "role", None) or "user",
        "seller_name": getattr(user, "seller_name", None) or "",
        "approval_status": getattr(user, "approval_status", None) or "approved",
        "created_at": getattr(user, "created_at", None),
        "updated_at": getattr(user, "updated_at", None),
        "is_current": current_user_id is not None and user.id == current_user_id,
    }


def _issue_token(user):
    role = getattr(user, "role", None) or "user"
    approval_status = getattr(user, "approval_status", None) or "approved"
    seller_name = getattr(user, "seller_name", None) or ""
    payload = {
        "user_id": user.id,
        "sub": user.username,
        "full_name": user.full_name,
        "email": user.email,
        "role": role,
        "seller_name": seller_name,
        "approval_status": approval_status,
        "exp": datetime.now(tz=timezone.utc) + timedelta(days=EXPIRE_DAYS),
    }
    token = jwt.encode(payload, SECRET_KEY, algorithm=ALGORITHM)
    return {
        "user_id": user.id,
        "token": token,
        "username": user.username,
        "full_name": user.full_name,
        "email": user.email,
        "role": role,
        "seller_name": seller_name,
        "approval_status": approval_status,
    }


def is_admin(payload) -> bool:
    return (payload or {}).get("role") == "admin"


def is_lead(payload) -> bool:
    return (payload or {}).get("role") == "lead"


def scoped_seller_name(payload) -> str:
    return ((payload or {}).get("seller_name") or (payload or {}).get("sub") or "").strip()


def require_seller_scope(payload) -> str:
    seller_name = ((payload or {}).get("seller_name") or "").strip()
    if not seller_name:
        raise HTTPException(status_code=403, detail="Account is not assigned to a seller")
    return seller_name


def scoped_user_filter(
    payload,
    requested_user_name: Optional[str] = None,
    db: Optional[Session] = None,
) -> Optional[str]:
    if is_admin(payload):
        return requested_user_name

    if is_lead(payload):
        requested = [
            value.strip()
            for value in str(requested_user_name or "").split(",")
            if value.strip()
        ]
        if not requested:
            return None
        if db is None:
            raise HTTPException(status_code=403, detail="Lead member scope could not be verified")
        lead_user_id = (payload or {}).get("user_id")
        allowed_rows = db.execute(text("""
            SELECT member.seller_name
            FROM lead_members membership
            JOIN users member ON member.id = membership.member_user_id
            WHERE membership.lead_user_id = :lead_user_id
              AND member.role = 'user'
              AND member.approval_status = 'approved'
              AND member.seller_name IS NOT NULL
        """), {"lead_user_id": lead_user_id}).fetchall()
        allowed = {
            str(row[0]).strip().casefold(): str(row[0]).strip()
            for row in allowed_rows
            if row and row[0]
        }
        unknown = [value for value in requested if value.casefold() not in allowed]
        if unknown:
            raise HTTPException(status_code=403, detail="You can only access your assigned team data")
        return ",".join(allowed[value.casefold()] for value in requested)

    seller_name = require_seller_scope(payload)
    requested = [
        value.strip()
        for value in str(requested_user_name or "").split(",")
        if value.strip()
    ]
    if requested and any(value.casefold() != seller_name.casefold() for value in requested):
        raise HTTPException(status_code=403, detail="You can only access your assigned seller data")
    return seller_name


def require_shop_access(db: Session, payload, shop_name: str) -> str:
    row = db.execute(
        text("SELECT user_name FROM shops WHERE shop_name = :shop_name"),
        {"shop_name": shop_name},
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Shop not found")

    owner = str(row[0] or "").strip()
    if is_lead(payload):
        # Row-level security already limits this lookup to shops owned by the
        # Lead's assigned team. Leads never receive write access below.
        return owner
    if not is_admin(payload) and owner.casefold() != require_seller_scope(payload).casefold():
        raise HTTPException(status_code=403, detail="You can only access your own shops")
    return owner


def _require_admin_payload(payload):
    if not is_admin(payload):
        raise HTTPException(status_code=403, detail="Chỉ admin mới có quyền truy cập")
    return payload


def _require_lead_payload(payload):
    if not is_lead(payload):
        raise HTTPException(status_code=403, detail="Only Lead accounts can manage team members")
    return payload


def _require_writable_payload(payload):
    if is_lead(payload):
        raise HTTPException(status_code=403, detail="Lead accounts have read-only data access")
    return payload


def request_scope_cache_key(payload) -> str:
    """Keep shared read caches isolated between admin, seller, and Lead scopes."""
    if is_admin(payload):
        return "admin"
    if is_lead(payload):
        return f"lead:{(payload or {}).get('user_id') or (payload or {}).get('sub') or 'unknown'}"
    return f"seller:{require_seller_scope(payload)}"


def _schema_cache_key(db: Session):
    bind = db.get_bind() if hasattr(db, "get_bind") else getattr(db, "bind", None)
    url = getattr(bind, "url", None)
    if url is not None:
        return str(url.render_as_string(hide_password=True))
    return id(bind)


def ensure_users_table(db: Session):
    key = _schema_cache_key(db)
    if key in _users_schema_ready:
        return

    with _users_schema_lock:
        if key in _users_schema_ready:
            return

        _ensure_users_table_uncached(db)
        _users_schema_ready.add(key)


def _ensure_users_table_uncached(db: Session):
    db.execute(text("""
        CREATE TABLE IF NOT EXISTS users (
            id SERIAL PRIMARY KEY,
            full_name VARCHAR(100) NOT NULL,
            username VARCHAR(50) UNIQUE NOT NULL,
            email VARCHAR(255),
            role VARCHAR(20) NOT NULL DEFAULT 'user',
            seller_name VARCHAR(100),
            approval_status VARCHAR(20) NOT NULL DEFAULT 'approved',
            password_hash VARCHAR(200) NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
        )
    """))
    db.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS email VARCHAR(255)"))
    db.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS role VARCHAR(20) NOT NULL DEFAULT 'user'"))
    db.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS seller_name VARCHAR(100)"))
    db.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS approval_status VARCHAR(20) NOT NULL DEFAULT 'approved'"))
    db.execute(text("ALTER TABLE users ADD COLUMN IF NOT EXISTS updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()"))
    db.execute(text("UPDATE users SET role = 'user' WHERE role IS NULL OR role NOT IN ('admin', 'lead', 'user')"))
    db.execute(text("""
        UPDATE users
        SET approval_status = 'approved'
        WHERE approval_status IS NULL OR approval_status NOT IN ('pending', 'approved')
    """))
    db.execute(text("UPDATE users SET role = 'admin', approval_status = 'approved' WHERE username = 'vinhtuong294'"))
    db.execute(text("""
        UPDATE users
        SET role = 'admin', approval_status = 'approved'
        WHERE id = (SELECT id FROM users ORDER BY id ASC LIMIT 1)
          AND NOT EXISTS (SELECT 1 FROM users WHERE role = 'admin')
    """))
    db.execute(text("""
        CREATE UNIQUE INDEX IF NOT EXISTS users_email_unique_idx
        ON users (LOWER(email))
        WHERE email IS NOT NULL
    """))
    db.execute(text("""
        CREATE TABLE IF NOT EXISTS password_reset_tokens (
            id SERIAL PRIMARY KEY,
            user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash VARCHAR(128) UNIQUE NOT NULL,
            expires_at TIMESTAMP NOT NULL,
            used_at TIMESTAMP,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
    """))
    db.execute(text("""
        CREATE INDEX IF NOT EXISTS password_reset_tokens_user_idx
        ON password_reset_tokens (user_id)
    """))
    db.commit()


def verify_token(
    credentials: HTTPAuthorizationCredentials = Depends(bearer_scheme),
    db: Session = Depends(get_db),
):
    token = credentials.credentials
    try:
        payload = jwt.decode(token, SECRET_KEY, algorithms=[ALGORITHM])
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    username = payload.get("sub")
    if not username:
        raise HTTPException(status_code=401, detail="Invalid token")

    ensure_users_table(db)
    user = _get_user_by_username(db, username)
    if not user:
        raise HTTPException(status_code=401, detail="Account not found")
    if (getattr(user, "approval_status", None) or "approved") != "approved":
        raise HTTPException(status_code=403, detail="Account is not approved")
    db.rollback()

    refreshed = dict(payload)
    refreshed.update({
        "user_id": user.id,
        "sub": user.username,
        "full_name": user.full_name,
        "email": user.email,
        "role": getattr(user, "role", None) or "user",
        "seller_name": getattr(user, "seller_name", None) or "",
        "approval_status": getattr(user, "approval_status", None) or "approved",
    })
    seller_scope = ADMIN_SCOPE if refreshed["role"] == "admin" else (
        refreshed["seller_name"] or f"__unassigned__:{refreshed['sub']}"
    )
    if refreshed["role"] == "lead":
        seller_scope = DENY_SCOPE
    set_database_scope(
        db,
        seller_scope,
        lead_user_id=user.id if refreshed["role"] == "lead" else None,
    )
    return refreshed


def verify_admin(payload=Depends(verify_token)):
    return _require_admin_payload(payload)


def verify_lead(payload=Depends(verify_token)):
    return _require_lead_payload(payload)


def verify_writable(payload=Depends(verify_token)):
    return _require_writable_payload(payload)


class RegisterRequest(BaseModel):
    full_name: str
    username: str
    email: str
    password: str


class LoginRequest(BaseModel):
    username: str
    password: str


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str


class AccountUpdateRequest(BaseModel):
    full_name: str
    username: str
    email: str


class PasswordUpdateRequest(BaseModel):
    current_password: str
    new_password: str


class UserAdminUpdateRequest(BaseModel):
    full_name: str
    username: str
    email: str
    role: str = "user"
    seller_name: Optional[str] = None
    approval_status: Optional[str] = None
    password: Optional[str] = None
    member_user_ids: Optional[list[int]] = None


class UserApprovalRequest(BaseModel):
    approval_status: str = "approved"
    seller_name: Optional[str] = None


@router.post("/register")
def register(req: RegisterRequest, db: Session = Depends(get_db)):
    ensure_users_table(db)

    full_name = req.full_name.strip()
    username = req.username.strip()
    email = req.email.strip().lower()

    if not full_name or not username or not email or not req.password:
        raise HTTPException(status_code=400, detail="All fields are required")
    if not EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Invalid email")
    if len(req.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")

    existing = db.execute(
        text("""
            SELECT username, email FROM users
            WHERE username = :u OR LOWER(email) = :email
        """),
        {"u": username, "email": email},
    ).fetchone()
    if existing:
        if existing.username == username:
            raise HTTPException(status_code=400, detail="Username already exists")
        raise HTTPException(status_code=400, detail="Email already exists")

    db.execute(
        text("""
            INSERT INTO users (full_name, username, email, role, seller_name, approval_status, password_hash)
            VALUES (:fn, :u, :email, 'user', :seller_name, 'pending', :p)
        """),
        {"fn": full_name, "u": username, "email": email, "seller_name": None, "p": hash_password(req.password)},
    )
    db.commit()
    return {"message": "Account registered and pending admin approval"}


@router.post("/login")
def login(req: LoginRequest, db: Session = Depends(get_db)):
    ensure_users_table(db)

    username_or_email = req.username.strip()
    user = db.execute(
        text("""
            SELECT id, full_name, username, email, role, seller_name, approval_status, password_hash
            FROM users
            WHERE username = :u OR LOWER(email) = LOWER(:u)
        """),
        {"u": username_or_email},
    ).fetchone()

    if not user or not verify_password(req.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Sai tên đăng nhập hoặc mật khẩu")
    if (getattr(user, "approval_status", None) or "approved") != "approved":
        raise HTTPException(status_code=403, detail="Tài khoản đang chờ admin duyệt")

    return _issue_token(user)


@router.get("/me")
def get_current_account(payload=Depends(verify_token), db: Session = Depends(get_db)):
    user = _get_user_by_username(db, payload.get("sub"))
    if not user:
        raise HTTPException(status_code=401, detail="Account not found")
    return _serialize_user(user)


@router.patch("/me")
def update_current_account(
    req: AccountUpdateRequest,
    payload=Depends(verify_token),
    db: Session = Depends(get_db),
):
    current_user = _get_user_by_username(db, payload.get("sub"))
    if not current_user:
        raise HTTPException(status_code=401, detail="Account not found")

    full_name, username, email = _validate_user_fields(req.full_name, req.username, req.email)

    conflict = db.execute(
        text("""
            SELECT id, username, email FROM users
            WHERE id <> :id
              AND (username = :username OR LOWER(email) = :email)
            LIMIT 1
        """),
        {"id": current_user.id, "username": username, "email": email},
    ).fetchone()
    if conflict:
        if conflict.username == username:
            raise HTTPException(status_code=400, detail="Username already exists")
        raise HTTPException(status_code=400, detail="Email already exists")

    db.execute(
        text("""
            UPDATE users
            SET full_name = :full_name, username = :username, email = :email, updated_at = NOW()
            WHERE id = :id
        """),
        {"id": current_user.id, "full_name": full_name, "username": username, "email": email},
    )
    db.commit()
    updated = _get_user_by_username(db, username)
    record_audit(db, payload, "profile_update", "user", str(current_user.id))
    return _issue_token(updated)


@router.patch("/me/password")
def update_current_password(
    req: PasswordUpdateRequest,
    payload=Depends(verify_token),
    db: Session = Depends(get_db),
):
    current_user = _get_user_by_username(db, payload.get("sub"))
    if not current_user:
        raise HTTPException(status_code=401, detail="Account not found")
    if not req.current_password or not req.new_password:
        raise HTTPException(status_code=400, detail="Vui lòng nhập mật khẩu hiện tại và mật khẩu mới")
    if len(req.new_password) < 6:
        raise HTTPException(status_code=400, detail="Mật khẩu mới cần ít nhất 6 ký tự")
    if not verify_password(req.current_password, current_user.password_hash):
        raise HTTPException(status_code=400, detail="Mật khẩu hiện tại không đúng")

    db.execute(
        text("UPDATE users SET password_hash = :password_hash, updated_at = NOW() WHERE id = :id"),
        {"id": current_user.id, "password_hash": hash_password(req.new_password)},
    )
    db.commit()
    record_audit(db, payload, "password_update", "user", str(current_user.id))
    return {"message": "Password updated successfully"}


@router.get("/users")
def list_users(payload=Depends(verify_admin), db: Session = Depends(get_db)):
    rows = db.execute(
        text("""
            SELECT id, full_name, username, email, role, seller_name, approval_status, password_hash, created_at, updated_at
            FROM users
            ORDER BY created_at DESC NULLS LAST, id DESC
        """)
    ).fetchall()
    current_user = _get_user_by_username(db, payload.get("sub"))
    current_user_id = current_user.id if current_user else None
    return {"users": [_serialize_user(row, current_user_id) for row in rows]}


@router.post("/users")
def create_user(
    req: UserAdminUpdateRequest,
    payload=Depends(verify_admin),
    db: Session = Depends(get_db),
):
    full_name, username, email = _validate_user_fields(req.full_name, req.username, req.email)
    role = _validate_role(req.role)
    approval_status = _validate_approval_status(req.approval_status or "approved")
    seller_name = _validate_account_seller_assignment(
        db,
        role,
        req.seller_name,
        approval_status,
    )
    password = (req.password or "").strip()
    if len(password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
    if db.execute(text("""
        SELECT 1 FROM users
        WHERE username = :username OR LOWER(email) = :email
    """), {"username": username, "email": email}).fetchone():
        raise HTTPException(status_code=400, detail="Username or email already exists")

    db.execute(text("""
        INSERT INTO users (
            full_name, username, email, role, seller_name, approval_status, password_hash
        ) VALUES (
            :full_name, :username, :email, :role, :seller_name, :approval_status, :password_hash
        )
    """), {
        "full_name": full_name,
        "username": username,
        "email": email,
        "role": role,
        "seller_name": seller_name,
        "approval_status": approval_status,
        "password_hash": hash_password(password),
    })
    created = _get_user_by_username(db, username)
    if role == "lead" and req.member_user_ids is not None:
        ensure_rbac_schema(db)
        _replace_lead_members(db, created.id, req.member_user_ids)
    db.commit()
    record_audit(
        db,
        payload,
        "create",
        "user",
        str(created.id),
        {"username": username, "role": role, "team_member_count": len(req.member_user_ids or []) if role == "lead" else 0},
    )
    return {"message": "User created successfully", "user": _serialize_user(created)}


@router.get("/sellers")
def get_sellers(_payload=Depends(verify_admin), db: Session = Depends(get_db)):
    return {"sellers": list_sellers(db)}


def _lead_team_members(db: Session, lead_user_id: int):
    return db.execute(text("""
        SELECT u.id, u.full_name, u.username, u.email, u.role, u.seller_name,
               u.approval_status, u.created_at, u.updated_at, membership.created_at AS added_at
        FROM lead_members membership
        JOIN users u ON u.id = membership.member_user_id
        WHERE membership.lead_user_id = :lead_user_id
          AND u.role = 'user'
          AND u.approval_status = 'approved'
          AND u.seller_name IS NOT NULL
        ORDER BY u.full_name, u.username
    """), {"lead_user_id": lead_user_id}).fetchall()


def _validate_lead_member_ids(db: Session, lead_user_id: int, member_user_ids: list[int]) -> list[int]:
    member_ids = list(dict.fromkeys(member_user_ids))
    if lead_user_id in member_ids:
        raise HTTPException(status_code=400, detail="A Lead cannot be added as their own member")
    if not member_ids:
        return []

    members = db.execute(text("""
        SELECT id, username, role, seller_name, approval_status
        FROM users
        WHERE id = ANY(CAST(:member_user_ids AS INTEGER[]))
    """), {"member_user_ids": member_ids}).fetchall()
    if len(members) != len(member_ids):
        raise HTTPException(status_code=400, detail="One or more selected members do not exist")

    invalid = [
        member for member in members
        if getattr(member, "role", None) != "user"
        or getattr(member, "approval_status", None) != "approved"
        or not getattr(member, "seller_name", None)
    ]
    if invalid:
        raise HTTPException(
            status_code=400,
            detail="Members must be approved user accounts assigned to a seller",
        )
    return member_ids


def _replace_lead_members(db: Session, lead_user_id: int, member_user_ids: list[int]):
    member_ids = _validate_lead_member_ids(db, lead_user_id, member_user_ids)
    db.execute(
        text("DELETE FROM lead_members WHERE lead_user_id = :lead_user_id"),
        {"lead_user_id": lead_user_id},
    )
    for member_user_id in member_ids:
        db.execute(text("""
            INSERT INTO lead_members (lead_user_id, member_user_id)
            VALUES (:lead_user_id, :member_user_id)
        """), {"lead_user_id": lead_user_id, "member_user_id": member_user_id})
    return member_ids


@router.get("/users/{lead_user_id}/team-members")
def list_lead_team_members(
    lead_user_id: int,
    _payload=Depends(verify_admin),
    db: Session = Depends(get_db),
):
    ensure_rbac_schema(db)
    lead = _get_user_by_id(db, lead_user_id)
    if not lead or getattr(lead, "role", None) != "lead":
        raise HTTPException(status_code=404, detail="Lead account not found")
    return {
        "members": [
            {**_serialize_user(row), "added_at": row.added_at}
            for row in _lead_team_members(db, lead_user_id)
        ]
    }


@router.patch("/users/{user_id}")
def update_user(
    user_id: int,
    req: UserAdminUpdateRequest,
    payload=Depends(verify_admin),
    db: Session = Depends(get_db),
):
    current_user = _get_user_by_username(db, payload.get("sub"))
    target = _get_user_by_id(db, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    full_name, username, email = _validate_user_fields(req.full_name, req.username, req.email)
    role = _validate_role(req.role)
    approval_status = _validate_approval_status(req.approval_status if req.approval_status is not None else getattr(target, "approval_status", "approved"))
    requested_seller_name = (
        req.seller_name
        if req.seller_name is not None
        else getattr(target, "seller_name", None)
    )
    seller_name = _validate_account_seller_assignment(
        db,
        role,
        requested_seller_name,
        approval_status,
    )
    selected_member_ids = None
    if role == "lead" and req.member_user_ids is not None:
        selected_member_ids = _validate_lead_member_ids(db, user_id, req.member_user_ids)

    if current_user and current_user.id == user_id and role != "admin":
        raise HTTPException(status_code=400, detail="Không thể hạ quyền admin của tài khoản đang đăng nhập")
    if current_user and current_user.id == user_id and approval_status != "approved":
        raise HTTPException(status_code=400, detail="Không thể chuyển tài khoản đang đăng nhập về chờ duyệt")

    conflict = db.execute(
        text("""
            SELECT id, username, email FROM users
            WHERE id <> :id
              AND (username = :username OR LOWER(email) = :email)
            LIMIT 1
        """),
        {"id": user_id, "username": username, "email": email},
    ).fetchone()
    if conflict:
        if conflict.username == username:
            raise HTTPException(status_code=400, detail="Username already exists")
        raise HTTPException(status_code=400, detail="Email already exists")

    params = {
        "id": user_id,
        "full_name": full_name,
        "username": username,
        "email": email,
        "role": role,
        "seller_name": seller_name,
        "approval_status": approval_status,
    }
    password = req.password or ""
    if password:
        if len(password) < 6:
            raise HTTPException(status_code=400, detail="Mật khẩu phải có ít nhất 6 ký tự")
        params["password_hash"] = hash_password(password)
        db.execute(
            text("""
                UPDATE users
                SET full_name = :full_name,
                    username = :username,
                    email = :email,
                    role = :role,
                    seller_name = :seller_name,
                    approval_status = :approval_status,
                    password_hash = :password_hash,
                    updated_at = NOW()
                WHERE id = :id
            """),
            params,
        )
    else:
        db.execute(
            text("""
                UPDATE users
                SET full_name = :full_name,
                    username = :username,
                    email = :email,
                    role = :role,
                    seller_name = :seller_name,
                    approval_status = :approval_status,
                    updated_at = NOW()
                WHERE id = :id
            """),
            params,
        )
    if role == "lead" and selected_member_ids is not None:
        _replace_lead_members(db, user_id, selected_member_ids)
    if role != "lead":
        db.execute(
            text("DELETE FROM lead_members WHERE lead_user_id = :user_id OR member_user_id = :user_id"),
            {"user_id": user_id},
        )
    elif getattr(target, "role", None) != "lead":
        db.execute(
            text("DELETE FROM lead_members WHERE member_user_id = :user_id"),
            {"user_id": user_id},
        )
    db.commit()
    if selected_member_ids is not None or getattr(target, "role", None) != role:
        clear_cache()

    updated = _get_user_by_id(db, user_id)
    record_audit(
        db, payload, "update", "user", str(user_id),
        {
            "username": updated.username,
            "role": updated.role,
            "approval_status": updated.approval_status,
            "team_member_count": len(selected_member_ids) if selected_member_ids is not None else None,
        },
    )
    result = {"message": "User updated successfully", "user": _serialize_user(updated, current_user.id if current_user else None)}
    if current_user and current_user.id == user_id:
        result.update(_issue_token(updated))
    return result


@router.patch("/users/{user_id}/approval")
def update_user_approval(
    user_id: int,
    req: UserApprovalRequest,
    payload=Depends(verify_admin),
    db: Session = Depends(get_db),
):
    current_user = _get_user_by_username(db, payload.get("sub"))
    target = _get_user_by_id(db, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")

    approval_status = _validate_approval_status(req.approval_status)
    requested_seller_name = (
        req.seller_name
        if req.seller_name is not None
        else getattr(target, "seller_name", None)
    )
    seller_name = _validate_account_seller_assignment(
        db,
        getattr(target, "role", None) or "user",
        requested_seller_name,
        approval_status,
        create_missing=approval_status == "approved",
    )
    if current_user and current_user.id == user_id and approval_status != "approved":
        raise HTTPException(status_code=400, detail="Không thể chuyển tài khoản đang đăng nhập về chờ duyệt")

    db.execute(
        text("""
            UPDATE users
            SET approval_status = :approval_status,
                seller_name = :seller_name,
                updated_at = NOW()
            WHERE id = :id
        """),
        {"id": user_id, "approval_status": approval_status, "seller_name": seller_name},
    )
    if (
        (getattr(target, "role", None) or "user") != "user"
        or approval_status != "approved"
        or not seller_name
    ):
        db.execute(
            text("DELETE FROM lead_members WHERE member_user_id = :user_id"),
            {"user_id": user_id},
        )
    db.commit()

    updated = _get_user_by_id(db, user_id)
    record_audit(
        db, payload, "approval_update", "user", str(user_id),
        {"approval_status": approval_status, "seller_name": seller_name},
    )
    return {"message": "User approval updated successfully", "user": _serialize_user(updated, current_user.id if current_user else None)}


@router.delete("/users/{user_id}")
def delete_user(
    user_id: int,
    payload=Depends(verify_admin),
    db: Session = Depends(get_db),
):
    current_user = _get_user_by_username(db, payload.get("sub"))
    target = _get_user_by_id(db, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="User not found")
    if current_user and current_user.id == user_id:
        raise HTTPException(status_code=400, detail="Không thể xóa tài khoản đang đăng nhập")

    target_username = target.username
    db.execute(text("DELETE FROM users WHERE id = :id"), {"id": user_id})
    db.commit()
    record_audit(db, payload, "delete", "user", str(user_id), {"username": target_username})
    return {"message": "User deleted successfully"}


@router.post("/forgot-password")
def forgot_password(req: ForgotPasswordRequest, db: Session = Depends(get_db)):
    ensure_users_table(db)

    email = (req.email or "").strip().lower()
    if not email or not EMAIL_RE.match(email):
        raise HTTPException(status_code=400, detail="Email không hợp lệ")

    response = {"message": PASSWORD_RESET_MESSAGE}
    user = db.execute(
        text("""
            SELECT id, full_name, email FROM users
            WHERE LOWER(email) = :email
            LIMIT 1
        """),
        {"email": email},
    ).fetchone()
    if not user:
        return response

    raw_token = secrets.token_urlsafe(32)
    reset_url = _build_reset_url(raw_token)
    db.execute(
        text("""
            INSERT INTO password_reset_tokens (user_id, token_hash, expires_at)
            VALUES (:user_id, :token_hash, :expires_at)
        """),
        {
            "user_id": user.id,
            "token_hash": _hash_reset_token(raw_token),
            "expires_at": _utc_now_naive() + timedelta(minutes=PASSWORD_RESET_TOKEN_MINUTES),
        },
    )
    db.commit()

    email_sent = _send_password_reset_email(user.email, getattr(user, "full_name", "") or "", reset_url)
    if not email_sent and _allow_dev_reset_token():
        response.update({
            "reset_token": raw_token,
            "reset_url": reset_url,
            "debug_message": "SMTP chưa cấu hình, dùng link reset local này.",
        })
    return response


@router.post("/reset-password")
def reset_password(req: ResetPasswordRequest, db: Session = Depends(get_db)):
    ensure_users_table(db)

    token = (req.token or "").strip()
    new_password = req.new_password or ""
    if not token or not new_password:
        raise HTTPException(status_code=400, detail="Vui lòng nhập token và mật khẩu mới")
    if len(new_password) < 6:
        raise HTTPException(status_code=400, detail="Mật khẩu mới cần ít nhất 6 ký tự")

    reset_row = db.execute(
        text("""
            SELECT id, user_id, expires_at, used_at
            FROM password_reset_tokens
            WHERE token_hash = :token_hash
            LIMIT 1
        """),
        {"token_hash": _hash_reset_token(token)},
    ).fetchone()
    if not reset_row or reset_row.used_at:
        raise HTTPException(status_code=400, detail="Link đặt lại mật khẩu không hợp lệ hoặc đã hết hạn")

    expires_at = _normalize_db_datetime(reset_row.expires_at)
    if expires_at < _utc_now_naive():
        raise HTTPException(status_code=400, detail="Link đặt lại mật khẩu không hợp lệ hoặc đã hết hạn")

    used_at = _utc_now_naive()
    db.execute(
        text("UPDATE users SET password_hash = :password_hash, updated_at = NOW() WHERE id = :user_id"),
        {"user_id": reset_row.user_id, "password_hash": hash_password(new_password)},
    )
    db.execute(
        text("""
            UPDATE password_reset_tokens
            SET used_at = :used_at
            WHERE user_id = :user_id AND used_at IS NULL
        """),
        {"user_id": reset_row.user_id, "used_at": used_at},
    )
    db.commit()
    return {"message": "Password reset successfully"}
