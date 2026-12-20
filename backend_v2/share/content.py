"""Site content (brand, contact, home page text, order options, store switch). It lives only in the database
(table site_settings) and is edited from the admin panel: no content is hard-coded in the application."""
import threading
import time

from sqlalchemy import select
from sqlalchemy.orm import Session

from database.models import SiteSetting

EDITABLE_KEYS = ("brand", "contact", "hero", "benefits", "banner", "orderModes", "paymentMethods", "store")

# Empty shapes only (structure, no wording). Until the owner fills a section in, it is simply empty.
EMPTY: dict = {
    "brand": {"name": "", "tagline": "", "themeLabel": ""},
    "contact": {"primary": "", "alternate": "", "orderSmsNumber": "", "upiId": ""},
    "hero": {"eyebrow": "", "titleLines": [], "subtitle": ""},
    "benefits": [],
    "banner": "",
    "orderModes": [],      # [{"key": "delivery" | "pickup", "label": "..."}]
    "paymentMethods": [],  # ["..."]
    "store": {"accepting_orders": True, "closed_message": "", "min_order": 0},
}

_TTL = 30.0
_lock = threading.Lock()
_cache: dict = {"at": 0.0, "data": None}


def clear_content_cache() -> None:
    with _lock:
        _cache["data"] = None


def _copy(data: dict) -> dict:
    import copy
    return copy.deepcopy(data)


def get_content(db: Session) -> dict:
    """Settings as a fresh dict (safe to modify). Cached for a few seconds; every admin write clears the cache."""
    with _lock:
        if _cache["data"] is not None and time.monotonic() - _cache["at"] < _TTL:
            return _copy(_cache["data"])
    data = _copy(EMPTY)
    for row in db.scalars(select(SiteSetting)):
        if row.key in EDITABLE_KEYS:
            data[row.key] = row.value
    with _lock:
        _cache["data"], _cache["at"] = _copy(data), time.monotonic()
    return data
