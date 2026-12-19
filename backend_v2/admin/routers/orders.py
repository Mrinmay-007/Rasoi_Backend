import re

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from database.models import Order
from database.session import get_db, get_read_db
from share.phone import normalise_phone
from share.status import FINAL, OrderStatus

from ..schemas import OrderAdminPatch, OrderOut, OrderSummary
from ..security import require
from ..services.order_service import apply_patch, archive

router = APIRouter(prefix="/api/v1/orders", tags=["orders-admin"])
_PHONEISH = re.compile(r"^[0-9+\-\s()]+$")


def _like_escape(s: str) -> str:
    return s.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


@router.get("", response_model=list[OrderOut])
def list_orders(
    response: Response,
    status: str | None = None,
    q: str | None = Query(None, max_length=60, description="code, customer name or phone"),
    include_archived: bool = False,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_read_db),
    _=Depends(require("orders:read")),
):
    query = select(Order)
    if not include_archived:
        query = query.where(Order.archived_at.is_(None))
    if status:
        query = query.where(Order.status == status)
    if q and q.strip():
        text = q.strip()
        if _PHONEISH.match(text):  # "98765 43210", "+91 98765 43210" and "9876543210" all find the same orders
            digits = re.sub(r"\D", "", text)
            full = normalise_phone(text)
            query = query.where(Order.phone == full if full else Order.phone.like(f"%{digits}%"))
        else:
            like = f"%{_like_escape(text)}%"
            query = query.where(or_(Order.code.ilike(like, escape="\\"), Order.customer_name.ilike(like, escape="\\")))
    response.headers["X-Total-Count"] = str(db.scalar(select(func.count()).select_from(query.subquery())))
    query = query.order_by(Order.created_at.desc(), Order.id.desc())
    return db.scalars(query.limit(limit).offset(offset)).all()


@router.get("/summary", response_model=OrderSummary)
def summary(db: Session = Depends(get_read_db), _=Depends(require("orders:read"))):
    """Tiny, cheap endpoint the panel polls (only while the browser tab is visible) to alert the kitchen."""
    new = db.scalar(select(func.count()).select_from(Order).where(
        Order.archived_at.is_(None), Order.status == OrderStatus.RECEIVED.value)) or 0
    open_ = db.scalar(select(func.count()).select_from(Order).where(
        Order.archived_at.is_(None), Order.status.not_in(FINAL))) or 0
    latest = db.scalar(select(func.coalesce(func.max(Order.id), 0))) or 0
    return OrderSummary(new_orders=new, open_orders=open_, latest_id=latest)


# {order_id:int}: only numeric ids belong here. Customer tracking uses /orders/{code} (RX...), so the two
# routes can share the /api/v1/orders prefix without one shadowing the other.
@router.get("/{order_id:int}", response_model=OrderOut)
def get_order(order_id: int, db: Session = Depends(get_read_db), _=Depends(require("orders:read"))):
    order = db.get(Order, order_id)
    if order is None:
        raise HTTPException(404, "Order not found")
    return order


@router.patch("/{order_id:int}", response_model=OrderOut)
def update_order(order_id: int, body: OrderAdminPatch, db: Session = Depends(get_db), admin=Depends(require("orders:write"))):
    order = db.get(Order, order_id, with_for_update=True)  # two staff changing one order wait for each other
    if order is None:
        raise HTTPException(404, "Order not found")
    apply_patch(db, order, body.model_dump(exclude_unset=True), admin)
    db.commit()
    return order


@router.delete("/{order_id:int}", status_code=204)
def archive_order(order_id: int, db: Session = Depends(get_db), admin=Depends(require("orders:archive"))):
    """Financial records are archived, never hard-deleted. Only delivered / cancelled orders can be archived.
    Archived orders leave the default lists but still count in revenue and can still be tracked by the customer."""
    order = db.get(Order, order_id, with_for_update=True)
    if order is None:
        raise HTTPException(404, "Order not found")
    archive(db, order, admin.username)
    db.commit()
    return Response(status_code=204)
