import threading
import time
from datetime import date, datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import Date, DateTime, String, cast, func, select
from sqlalchemy.orm import Session

from database.models import Category, Dish, Order, OrderItem
from database.session import get_read_db
from share.config import get_settings
from share.status import FINAL, OrderStatus

from ..schemas import StatsOut
from ..security import require

router = APIRouter(prefix="/api/v1/dashboard", tags=["dashboard"])

_TTL = 30.0  # the numbers may be up to 30 s old; the dashboard is a summary, not a till
_lock = threading.Lock()
_cache: dict = {"at": 0.0, "data": None}


def clear_dashboard_cache() -> None:
    with _lock:
        _cache["data"] = None


def _compute(db: Session) -> StatsOut:
    offset = timedelta(minutes=get_settings().tz_offset_minutes)
    cancelled = OrderStatus.CANCELLED.value
    now_local = datetime.now(timezone.utc) + offset
    today_start = now_local.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=None)
    week_start = today_start - timedelta(days=6)
    window_start_utc = (week_start - offset).replace(tzinfo=timezone.utc)

    # Revenue and order totals include archived orders (archiving only hides a row from the lists), so the
    # reported figures never shrink because of housekeeping. Cancelled orders earn nothing.
    by_status, total_orders, total_revenue = {}, 0, 0
    for status, n, rev in db.execute(select(Order.status, func.count(), func.coalesce(func.sum(Order.total), 0)).group_by(Order.status)):
        by_status[status] = n
        total_orders += n
        if status != cancelled:
            total_revenue += int(rev)
    pending = sum(n for s, n in by_status.items() if s not in FINAL)

    if db.bind.dialect.name == "sqlite":
        total_minutes = get_settings().tz_offset_minutes
        sign = "+" if total_minutes >= 0 else "-"
        hours, minutes = divmod(abs(total_minutes), 60)
        sqlite_offset = f"{sign}{hours:02d}:{minutes:02d}"
        local_day = func.strftime("%Y-%m-%d", Order.created_at, sqlite_offset)
    else:
        local_day = cast(func.timezone("UTC", Order.created_at, type_=DateTime) + offset, Date)
    per_day = {
        (date.fromisoformat(d) if isinstance(d, str) else d): (n, int(rev))
        for d, n, rev in db.execute(
            select(local_day, func.count(), func.coalesce(func.sum(Order.total), 0))
            .where(Order.created_at >= window_start_utc, Order.status != cancelled).group_by(local_day))
    }
    days = []
    for i in range(7):
        d: date = (week_start + timedelta(days=i)).date()
        n, rev = per_day.get(d, (0, 0))
        days.append({"date": d.isoformat(), "orders": n, "revenue": rev})
    today = days[-1]

    # grouped by dish id (a renamed dish stays one row; the current name is shown); deleted dishes group by snapshot name
    qty = func.sum(OrderItem.qty)
    top = db.execute(
        select(func.coalesce(Dish.name, func.max(OrderItem.name)), qty)
        .select_from(OrderItem).join(Order, Order.id == OrderItem.order_id)
        .outerjoin(Dish, Dish.id == OrderItem.dish_id)
        .where(Order.status != cancelled)
        .group_by(func.coalesce(cast(OrderItem.dish_id, String), OrderItem.name), Dish.name)
        .order_by(qty.desc()).limit(5)
    ).all()

    # items of dishes that were deleted or have no category still count, under "Uncategorised"
    line = func.sum(OrderItem.price_at_order * OrderItem.qty)
    cat_name = func.coalesce(Category.name, "Uncategorised")
    by_cat = db.execute(
        select(cat_name, line)
        .select_from(OrderItem).join(Order, Order.id == OrderItem.order_id)
        .outerjoin(Dish, Dish.id == OrderItem.dish_id).outerjoin(Category, Category.id == Dish.category_id)
        .where(Order.status != cancelled)
        .group_by(cat_name).order_by(line.desc())
    ).all()

    return StatsOut(
        today_orders=today["orders"], today_revenue=today["revenue"], total_orders=total_orders,
        total_revenue=total_revenue, pending_orders=pending, by_status=by_status, last7=days,
        top_dishes=[{"name": n, "qty": int(q)} for n, q in top],
        revenue_by_category=[{"category": n, "revenue": int(r)} for n, r in by_cat],
    )


@router.get("/stats", response_model=StatsOut)
def stats(db: Session = Depends(get_read_db), _=Depends(require("dashboard:read"))):
    with _lock:
        if _cache["data"] is not None and time.monotonic() - _cache["at"] < _TTL:
            return _cache["data"]
    data = _compute(db)
    with _lock:
        _cache["data"], _cache["at"] = data, time.monotonic()
    return data
