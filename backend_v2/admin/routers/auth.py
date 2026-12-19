from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Admin
from database.session import get_db, get_read_db
from share.ratelimit import RateLimiter

from ..schemas import LoginIn, MeOut, PasswordChangeIn, TokenOut
from ..security import PERMISSIONS, current_admin, hash_password, invalidate_admin, issue_token, verify_or_dummy
from ..services.audit import record

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
login_limit = RateLimiter("login", 5, 60)  # 5 attempts per minute per client address
user_login_limit = RateLimiter("login-user", 10, 600, by_ip=False)  # 10 per 10 minutes per username, from anywhere


@router.post("/login", response_model=TokenOut, dependencies=[Depends(login_limit)])
def login(body: LoginIn, db: Session = Depends(get_read_db)):
    name = body.username.strip().lower()
    user_login_limit.hit(name)
    admin = db.scalar(select(Admin).where(Admin.username == name))
    ok = verify_or_dummy(admin, body.password)  # same cost whether or not the user exists
    # same message for unknown user, wrong password and disabled account
    if admin is None or not admin.is_active or not ok:
        raise HTTPException(401, "Wrong username or password")
    return TokenOut(access_token=issue_token(admin), role=admin.role)


@router.post("/logout", status_code=204)
def logout(me=Depends(current_admin), db: Session = Depends(get_db)):
    """Revokes every token this admin holds (token_version), e.g. after a lost phone."""
    admin = db.get(Admin, me.id)
    admin.token_version += 1
    db.commit()
    invalidate_admin(me.id)


@router.post("/password", status_code=204)
def change_password(body: PasswordChangeIn, me=Depends(current_admin), db: Session = Depends(get_db)):
    admin = db.get(Admin, me.id)
    if not verify_or_dummy(admin, body.current_password):
        raise HTTPException(403, "Current password is wrong")
    admin.password_hash = hash_password(body.new_password)
    admin.token_version += 1  # every other signed-in device is signed out
    record(db, admin.username, "auth.password", "admin", admin.id)
    db.commit()
    invalidate_admin(me.id)


@router.get("/me", response_model=MeOut)
def me(admin=Depends(current_admin)):
    return MeOut(username=admin.username, role=admin.role, permissions=sorted(PERMISSIONS.get(admin.role, set())))
