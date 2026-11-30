"""Đăng nhập, phân quyền tối thiểu (admin / gate_staff / viewer) và xác thực gateway."""

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta

import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from sqlalchemy.orm import Session

from checkin.backend.db import get_db
from checkin.backend.models import User
from checkin.config import get_settings

ROLES = ("admin", "gate_staff", "viewer")
COOKIE_NAME = "checkin_token"
_PBKDF2_ITER = 240_000


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), _PBKDF2_ITER).hex()
    return f"pbkdf2_sha256${_PBKDF2_ITER}${salt}${digest}"


def verify_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt, digest = stored.split("$")
    except ValueError:
        return False
    calc = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations)).hex()
    return hmac.compare_digest(calc, digest)


def create_token(user: User) -> str:
    settings = get_settings()
    payload = {
        "sub": str(user.user_id),
        "role": user.role,
        "exp": datetime.now(UTC) + timedelta(minutes=settings.jwt_expire_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm="HS256")


def _token_from_request(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:]
    return request.cookies.get(COOKIE_NAME)


def token_claims(request: Request) -> dict:
    """Xác thực token không cần truy vấn DB (dùng cho kết nối SSE lâu dài)."""
    token = _token_from_request(request)
    if not token:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Chưa đăng nhập")
    try:
        return jwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Phiên đăng nhập không hợp lệ") from None


def current_user(request: Request, db: Session = Depends(get_db)) -> User:
    payload = token_claims(request)
    user = db.get(User, int(payload["sub"]))
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Tài khoản không hợp lệ")
    return user


def require_roles(*roles: str):
    def dep(user: User = Depends(current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Không đủ quyền")
        return user

    return dep


require_admin = require_roles("admin")
require_any = require_roles(*ROLES)


def require_gateway(x_gateway_key: str = Header(default="")) -> None:
    if not hmac.compare_digest(x_gateway_key, get_settings().gateway_api_key):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sai khóa gateway")
