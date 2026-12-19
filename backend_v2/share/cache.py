"""In-process caches for the public menu. One API instance = one cache; with several instances a change shows up
everywhere within the TTL (30 s). Every admin write that changes what customers see calls clear_public_caches()."""
import threading

from .content import clear_content_cache

MENU_TTL = 30.0
menu_lock = threading.Lock()
menu_cache: dict = {"at": 0.0, "body": None, "etag": None}


def clear_public_caches() -> None:
    with menu_lock:
        menu_cache["body"] = None
    clear_content_cache()
