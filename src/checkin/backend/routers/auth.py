from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from checkin.backend.auth import (
    COOKIE_NAME,
    create_token,
    current_user,
    hash_password,
    require_admin,
    verify_password,
)
from checkin.backend.db import get_db
from checkin.backend.models import User
from checkin.backend.schemas import LoginIn, UserIn, UserOut, UserUpdate
from checkin.backend.services.common import audit
from checkin.config import get_settings

router = APIRouter(prefix="/api", tags=["auth"])


@router.post("/auth/login")
def login(body: LoginIn, response: Response, db: Session = Depends(get_db)):
    user = db.scalar(select(User).where(User.username == body.username))
    if user is None or not user.is_active or not verify_password(body.password, user.password_hash):
        raise HTTPException(401, "Sai tên đăng nhập hoặc mật khẩu")
    token = create_token(user)
    response.set_cookie(
        COOKIE_NAME, token, httponly=True, samesite="strict", max_age=get_settings().jwt_expire_minutes * 60
    )
    audit(db, user.user_id, "login", "user", user.user_id)
    db.commit()
    return {"access_token": token, "token_type": "bearer", "user": UserOut.model_validate(user)}


@router.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(COOKIE_NAME)
    return {"ok": True}


@router.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(current_user)):
    return user


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(require_admin)):
    return db.scalars(select(User).order_by(User.username)).all()


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserIn, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    if db.scalar(select(User).where(User.username == body.username)):
        raise HTTPException(409, "Tên đăng nhập đã tồn tại")
    user = User(username=body.username, password_hash=hash_password(body.password), role=body.role)
    db.add(user)
    db.flush()
    audit(db, admin.user_id, "create", "user", user.user_id, role=body.role)
    db.commit()
    return user


@router.patch("/users/{user_id}", response_model=UserOut)
def update_user(user_id: int, body: UserUpdate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    user = db.get(User, user_id) or _404()
    if body.password:
        user.password_hash = hash_password(body.password)
    if body.role:
        user.role = body.role
    if body.is_active is not None:
        user.is_active = body.is_active
    audit(db, admin.user_id, "update", "user", user_id, fields=sorted(body.model_dump(exclude_none=True)))
    db.commit()
    return user


def _404():
    raise HTTPException(404, "Không tìm thấy")
