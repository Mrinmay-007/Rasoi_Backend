import hashlib
import re

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Order
from database.session import get_db, get_read_db
from share.phone import normalise_phone
from share.ratelimit import RateLimiter

from ..schemas import OrderIn, OrderTrackOut
from ..services.order_service import create_order

router = APIRouter(prefix="/api/v1", tags=["orders"])
order_limit = RateLimiter("orders", 10, 60)  # per client address
phone_limit = RateLimiter("orders-phone", 5, 600, by_ip=False)  # per phone number: 5 orders in 10 minutes
track_limit = RateLimiter("track", 20, 60)
_KEY_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")


@router.post("/orders", response_model=OrderTrackOut, status_code=201, dependencies=[Depends(order_limit)])
def place_order(body: OrderIn, response: Response, db: Session = Depends(get_db),
                idempotency_key: str | None = Header(default=None)):
    """201 = saved. 200 = this checkout was already saved (retry / double tap); the original order is returned."""
    if idempotency_key is not None and not _KEY_RE.match(idempotency_key):
        raise HTTPException(422, "Invalid Idempotency-Key")
    phone_limit.hit(body.phone)
    order, created = create_order(db, body, idempotency_key)
    if not created:
        response.status_code = 200
    return order


@router.get("/orders/{code}", response_model=OrderTrackOut, dependencies=[Depends(track_limit)])
def track_order(code: str, request: Request, phone: str = Query(min_length=8, max_length=30),
                db: Session = Depends(get_read_db)):
    """Order code + the phone used to order. Same 404 for 'no such order' and 'wrong phone'.
    Answers 304 when nothing changed since the last poll."""
    order = db.scalar(select(Order).where(Order.code == code.upper()))
    if order is None or order.phone != normalise_phone(phone):
        raise HTTPException(404, "Order not found")
    body = OrderTrackOut.model_validate(order).model_dump_json().encode()
    etag = 'W/"' + hashlib.md5(body).hexdigest() + '"'
    headers = {"ETag": etag, "Cache-Control": "private, no-cache"}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type="application/json", headers=headers)
