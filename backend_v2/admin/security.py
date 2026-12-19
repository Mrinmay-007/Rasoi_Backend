"""Staff authentication: Argon2id password hashes, short-lived JWTs with iss/aud/exp/iat/sub/role,
revocation through admins.token_version, and role checks on every protected route."""
import threading
import time
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from database.models import Admin
from database.session import ReadSession
from share.config import get_settings

_ph = PasswordHasher()
_bearer = HTTPBearer(auto_error=False)
# Verified when the username does not exist, so "unknown user" costs the same time as "wrong password".
_DUMMY_HASH = _ph.hash("timing-equaliser-not-a-real-password")

_READ = {"dishes:read", "orders:read"}
_ORDERS = {"orders:write", "orders:payment", "orders:archive"}
# what each role may do; checked by require(...)
PERMISSIONS = {
    "owner": _READ | _ORDERS | {"dishes:write", "settings:write", "dashboard:read", "staff:manage"},
    "manager": _READ | _ORDERS | {"dishes:write", "settings:write", "dashboard:read"},
    # kitchen: move orders along and assign riders, but not mark payments or archive records
    "kitchen": _READ | {"orders:write"},
}


def hash_password(pw: str) -> str:
    return _ph.hash(pw)


def verify_password(hashed: str, pw: str) -> bool:
    try:
        return _ph.verify(hashed, pw)
    except (VerifyMismatchError, InvalidHashError):
        return False


def verify_or_dummy(admin: Admin | None, pw: str) -> bool:
    """Always spends one password-hash check of time, whether or not the account exists."""
    ok = verify_password(admin.password_hash if admin else _DUMMY_HASH, pw)
    return bool(admin) and ok


def issue_token(admin: Admin) -> str:
    s = get_settings()
    now = datetime.now(timezone.utc)
    claims = {"sub": str(admin.id), "role": admin.role, "tv": admin.token_version, "iss": s.jwt_issuer,
              "aud": s.jwt_audience, "iat": now, "exp": now + timedelta(minutes=s.jwt_expire_minutes)}
    return jwt.encode(claims, s.jwt_secret, algorithm="HS256")


# ---- short in-process cache of the admin row: the database is asked at most once per 20 s per admin ----
_TTL = 20.0
_lock = threading.Lock()
_cache: dict[int, tuple[float, SimpleNamespace | None]] = {}


def invalidate_admin(admin_id: int | None = None) -> None:
    """Call after logout, password change, disable or role change so the change is seen at once (this instance)."""
    with _lock:
        _cache.clear() if admin_id is None else _cache.pop(admin_id, None)


def _load(admin_id: int) -> SimpleNamespace | None:
    now = time.monotonic()
    with _lock:
        hit = _cache.get(admin_id)
        if hit and now - hit[0] < _TTL:
            return hit[1]
    with ReadSession() as db:
        row = db.get(Admin, admin_id)
        snap = None if row is None else SimpleNamespace(
            id=row.id, username=row.username, role=row.role, is_active=row.is_active, token_version=row.token_version)
    with _lock:
        if len(_cache) > 500:
            _cache.clear()
        _cache[admin_id] = (now, snap)
    return snap


def current_admin(creds: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> SimpleNamespace:
    if creds is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    s = get_settings()
    try:
        payload = jwt.decode(creds.credentials, s.jwt_secret, algorithms=["HS256"],
                             audience=s.jwt_audience, issuer=s.jwt_issuer,
                             options={"require": ["sub", "exp", "iat", "iss", "aud"]})
    except jwt.PyJWTError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    admin = _load(int(payload["sub"])) if str(payload.get("sub", "")).isdigit() else None
    # the role comes from the database, never from the token; a token from before a revoke/disable is refused
    if admin is None or not admin.is_active or admin.token_version != payload.get("tv"):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or expired token")
    return admin


def has_permission(admin, permission: str) -> bool:
    return permission in PERMISSIONS.get(admin.role, set())


def require(permission: str):
    def dependency(admin=Depends(current_admin)):
        if not has_permission(admin, permission):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Your role cannot do this")
        return admin
    return dependency


def utc_now() -> datetime:
    return datetime.now(timezone.utc)
