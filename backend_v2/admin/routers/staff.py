"""Staff accounts (owner only)."""
from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.models import Admin
from database.session import get_db, get_read_db

from ..schemas import StaffIn, StaffOut, StaffPatch
from ..security import hash_password, invalidate_admin, require
from ..services.audit import record

router = APIRouter(prefix="/api/v1/staff", tags=["staff"])


def _active_owners(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(Admin).where(Admin.role == "owner", Admin.is_active.is_(True))) or 0


@router.get("", response_model=list[StaffOut])
def list_staff(db: Session = Depends(get_read_db), _=Depends(require("staff:manage"))):
    return db.scalars(select(Admin).order_by(Admin.id)).all()


@router.post("", response_model=StaffOut, status_code=201)
def create_staff(body: StaffIn, db: Session = Depends(get_db), me=Depends(require("staff:manage"))):
    admin = Admin(username=body.username, password_hash=hash_password(body.password), role=body.role)
    db.add(admin)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "This username is already taken")
    record(db, me.username, "staff.create", "admin", admin.id, role=admin.role)
    db.commit()
    return admin


@router.patch("/{admin_id}", response_model=StaffOut)
def update_staff(admin_id: int, body: StaffPatch, db: Session = Depends(get_db), me=Depends(require("staff:manage"))):
    admin = db.get(Admin, admin_id, with_for_update=True)
    if admin is None:
        raise HTTPException(404, "Staff account not found")
    data = body.model_dump(exclude_unset=True)
    losing_owner = admin.role == "owner" and admin.is_active and (
        data.get("role", "owner") != "owner" or data.get("is_active", True) is False)
    if losing_owner and _active_owners(db) <= 1:
        raise HTTPException(409, "There must always be one active owner")
    if "role" in data and data["role"] is not None:
        admin.role = data["role"]
    if data.get("is_active") is not None:
        admin.is_active = data["is_active"]
    if data.get("password"):
        admin.password_hash = hash_password(data["password"])
    admin.token_version += 1  # any change signs that person out of every device
    record(db, me.username, "staff.update", "admin", admin_id, fields=sorted(k for k in data if k != "password"),
           password_reset="password" in data)
    db.commit()
    invalidate_admin(admin_id)
    return admin
