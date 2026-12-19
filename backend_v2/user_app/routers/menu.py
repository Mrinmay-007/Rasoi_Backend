import hashlib
import json
import time

from fastapi import APIRouter, Depends, Request, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import Category, Dish
from database.session import get_read_db
from share.cache import MENU_TTL, menu_cache, menu_lock
from share.config import get_settings
from share.content import get_content
from share.media import image_url

from ..schemas import CategoryOut

router = APIRouter(prefix="/api/v1", tags=["menu"])
_HEADERS = {"Cache-Control": "public, max-age=30, stale-while-revalidate=60"}


def build_menu(db: Session) -> dict:
    """Site content plus `categories`, `dishes` (each with a `category_id`) and `featuredDishIds`."""
    base = get_settings().media_base_url
    dishes = db.scalars(
        select(Dish).where(Dish.is_available.is_(True), Dish.archived_at.is_(None)).order_by(Dish.sort_order, Dish.id)
    ).all()
    active = {c.id: c for c in db.scalars(
        select(Category).where(Category.is_active.is_(True)).order_by(Category.sort_order, Category.id))}
    used = {d.category_id for d in dishes}
    data = get_content(db)
    data["categories"] = [CategoryOut.model_validate(c).model_dump() for c in active.values() if c.id in used]
    # dishes of a deactivated category are shown without a category rather than hidden
    data["dishes"] = [
        {"id": d.id, "name": d.name, "price": d.price, "description": d.description,
         "image": image_url(d.image, base), "category_id": d.category_id if d.category_id in active else None}
        for d in dishes
    ]
    data["featuredDishIds"] = [d.id for d in dishes if d.is_featured]
    return data


@router.get("/menu")
def menu(request: Request, db: Session = Depends(get_read_db)):
    """Cached for 30 s in this process (cleared by any admin change) and for browsers / CDN via Cache-Control + ETag."""
    with menu_lock:
        fresh = menu_cache["body"] is not None and time.monotonic() - menu_cache["at"] < MENU_TTL
        body, etag = (menu_cache["body"], menu_cache["etag"]) if fresh else (None, None)
    if body is None:
        body = json.dumps(build_menu(db), ensure_ascii=False, separators=(",", ":")).encode()
        etag = 'W/"' + hashlib.md5(body).hexdigest() + '"'
        with menu_lock:
            menu_cache.update(body=body, etag=etag, at=time.monotonic())
    headers = {**_HEADERS, "ETag": etag}
    if request.headers.get("if-none-match") == etag:
        return Response(status_code=304, headers=headers)
    return Response(content=body, media_type="application/json", headers=headers)
