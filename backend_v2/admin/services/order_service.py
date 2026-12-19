"""The only place an order's status may change. Validates the transition, writes history, audit and the
notification outbox event in the caller's transaction."""
from fastapi import HTTPException
from sqlalchemy.orm import Session

from database.models import Order, OrderStatusHistory, OutboxEvent
from share.status import FINAL, OrderStatus, allowed_next

from ..security import has_permission, utc_now
from .audit import record

STATUS_VALUES = {s.value for s in OrderStatus}


def change_status(db: Session, order: Order, new_status: str, actor: str, note: str = "") -> None:
    if new_status not in STATUS_VALUES:
        raise HTTPException(422, "Invalid status")
    if new_status == order.status:
        return
    if new_status not in allowed_next(order.status, order.is_delivery):
        raise HTTPException(409, f"Cannot move an order from '{order.status}' to '{new_status}'")
    old = order.status
    order.status = new_status
    if new_status == OrderStatus.DELIVERED.value:
        order.delivered_at = utc_now()  # starts the retention countdown
    db.add(OrderStatusHistory(order_id=order.id, old_status=old, new_status=new_status, changed_by=actor, note=note[:200]))
    # no phone or address in the event: only what a notification needs to look the order up
    db.add(OutboxEvent(event_type="order.status_changed", aggregate_id=order.code,
                       payload={"code": order.code, "status": new_status}))
    record(db, actor, "order.status", "order", order.id, old=old, new=new_status)


def apply_patch(db: Session, order: Order, data: dict, admin) -> None:
    if data.get("payment_status") is not None and not has_permission(admin, "orders:payment"):
        raise HTTPException(403, "Your role cannot change payment status")
    actor = admin.username
    if "status" in data and data["status"] is not None:
        change_status(db, order, data.pop("status"), actor)
    for field in ("payment_status", "rider_name", "rider_phone", "eta"):
        if field in data:
            if field == "payment_status" and data[field] is None:
                continue  # an explicit null must not blank a column that has a CHECK constraint
            old = getattr(order, field)
            setattr(order, field, data[field] or "")
            if old != getattr(order, field):
                record(db, actor, f"order.{field}", "order", order.id)


def archive(db: Session, order: Order, actor: str) -> None:
    """Archive = hide from lists. Only finished orders may be archived: a live order must stay visible to the
    kitchen and trackable by the customer."""
    if order.status not in FINAL:
        raise HTTPException(409, "Only delivered or cancelled orders can be removed from the list")
    order.archived_at = utc_now()
    record(db, actor, "order.archive", "order", order.id)
