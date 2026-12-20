import hashlib
import json
import secrets

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from database.models import Dish, Order, OrderItem, OrderStatusHistory, OutboxEvent
from share.content import get_content

from ..schemas import OrderIn

_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no look-alike characters


def _new_code() -> str:
    return "RX" + "".join(secrets.choice(_ALPHABET) for _ in range(6))


def find_by_key(db: Session, key: str) -> Order | None:
    return db.scalar(select(Order).where(Order.idempotency_key == key))


def _fingerprint(body: OrderIn, qty_by_dish: dict[int, int]) -> str:
    """Hash of everything that makes this checkout what it is (not the prices: those come from the database)."""
    data = {"n": body.name, "p": body.phone, "m": body.mode, "a": body.address, "c": body.delivery_contact,
            "pay": body.payment_method, "i": sorted(qty_by_dish.items())}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _replay(old: Order, fingerprint: str) -> tuple[Order, bool]:
    """Same key + same cart = the original order. Same key + a different cart is a client bug: refuse, never drop items."""
    if old.payload_hash is not None and old.payload_hash != fingerprint:
        raise HTTPException(409, {"code": "idempotency_conflict",
                                  "message": "This checkout key was already used for a different order"})
    return old, False


def _constraint(e: IntegrityError) -> str:
    diag = getattr(e.orig, "diag", None)
    return (getattr(diag, "constraint_name", "") or "").lower()


def create_order(db: Session, body: OrderIn, idem_key: str | None) -> tuple[Order, bool]:
    """Validate, price from the database, and save order + items + status history + outbox event in ONE
    transaction. Returns (order, created). A retry with the same idempotency key and cart returns the original."""
    qty_by_dish: dict[int, int] = {}
    for it in body.items:  # merge duplicate lines
        qty_by_dish[it.dish_id] = qty_by_dish.get(it.dish_id, 0) + it.qty
    fingerprint = _fingerprint(body, qty_by_dish)
    if idem_key:
        old = find_by_key(db, idem_key)
        if old is not None:
            if old.payload_hash is None and old.phone != body.phone:  # order saved before payload hashes existed
                raise HTTPException(409, {"code": "idempotency_conflict", "message": "This checkout key was already used"})
            return _replay(old, fingerprint)

    content = get_content(db)
    store = content["store"]
    if not store.get("accepting_orders", True):
        raise HTTPException(409, {"code": "store_closed",
                                  "message": store.get("closed_message") or "We are not taking orders right now."})
    modes = {m["key"]: m["label"] for m in content["orderModes"]}
    if body.mode not in modes:
        raise HTTPException(422, "Invalid order option")
    if body.payment_method not in content["paymentMethods"]:
        raise HTTPException(422, "Invalid payment method")
    is_delivery = body.mode == "delivery"  # decided by the option's key, never by its position or wording
    if is_delivery and len(body.address) < 5:
        raise HTTPException(422, "Delivery address is required for home delivery")

    dishes = {d.id: d for d in db.scalars(select(Dish).where(Dish.id.in_(qty_by_dish)))}
    unavailable = [{"dish_id": i, "name": dishes[i].name if i in dishes else ""} for i in qty_by_dish
                   if i not in dishes or not dishes[i].is_available or dishes[i].archived_at is not None]
    if unavailable:
        raise HTTPException(409, {"code": "items_unavailable", "message": "Some items are no longer available",
                                  "items": unavailable})

    items, total = [], 0
    for dish_id, qty in qty_by_dish.items():
        d = dishes[dish_id]
        if qty > 50:
            raise HTTPException(422, "Quantity too large")
        total += d.price * qty  # never trust a client price
        items.append(OrderItem(dish_id=d.id, name=d.name, price_at_order=d.price, qty=qty))
    minimum = int(store.get("min_order") or 0)
    if total < minimum:
        raise HTTPException(422, {"code": "min_order", "message": f"The minimum order is ₹{minimum}", "min_order": minimum})

    for _ in range(5):  # order-code collisions are astronomically rare, but handle them
        order = Order(
            code=_new_code(), idempotency_key=idem_key, payload_hash=fingerprint, customer_name=body.name,
            phone=body.phone, mode=modes[body.mode], is_delivery=is_delivery, address=body.address,
            payment_method=body.payment_method, delivery_contact=body.delivery_contact, total=total, items=items,
        )
        db.add(order)
        try:
            db.flush()
            db.add(OrderStatusHistory(order_id=order.id, old_status=None, new_status=order.status, changed_by="customer"))
            # no phone or address in the event: only what a kitchen notification needs to look the order up
            db.add(OutboxEvent(event_type="order.placed", aggregate_id=order.code,
                               payload={"code": order.code, "total": order.total, "mode": order.mode,
                                        "items": [{"name": i.name, "qty": i.qty} for i in items]}))
            db.commit()
            return order, True
        except IntegrityError as e:
            db.rollback()
            name = _constraint(e)
            if idem_key and (
                "idempotency" in name or db.bind.dialect.name == "sqlite"
            ) and (old := find_by_key(db, idem_key)) is not None:  # concurrent double-tap
                return _replay(old, fingerprint)
            if "code" not in name:
                raise HTTPException(409, "Could not save the order, please try again")
            items = [OrderItem(dish_id=i.dish_id, name=i.name, price_at_order=i.price_at_order, qty=i.qty) for i in items]
    raise HTTPException(503, "Could not create the order, please try again")
