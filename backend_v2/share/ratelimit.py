import threading
import time
from collections import deque

from fastapi import HTTPException, Request, status

from .config import get_settings


def client_ip(request: Request, behind_proxy: bool, hops: int = 1, header: str = "") -> str:
    """The real client address. Behind a hosting proxy every request comes from the proxy, so one shared limit
    would lock out all customers at once. Each proxy appends the address it saw to X-Forwarded-For, so with
    `hops` proxies in front the client is the entry `hops` places from the end (earlier entries can be forged)."""
    if behind_proxy:
        if header and request.headers.get(header):
            return request.headers[header].split(",")[0].strip()
        parts = [p.strip() for p in request.headers.get("x-forwarded-for", "").split(",") if p.strip()]
        if parts:
            return parts[max(0, len(parts) - max(1, hops))]
    return request.client.host if request.client else "unknown"


class RateLimiter:
    """FastAPI dependency (per client IP) and `hit(key)` for any other key (phone, username).
    In-memory sliding window by default (one process). Set REDIS_URL to share counters across instances."""

    def __init__(self, name: str, max_calls: int, per_seconds: int, by_ip: bool = True):
        s = get_settings()
        self.name, self.max, self.per, self.by_ip = name, max_calls, per_seconds, by_ip
        self.settings = s
        self.hits: dict[str, deque] = {}
        self._lock = threading.Lock()
        self._last_sweep = time.monotonic()
        self._redis = None
        self._redis_down_until = 0.0
        if s.redis_url:
            import redis
            self._redis = redis.Redis.from_url(s.redis_url, socket_timeout=0.25, socket_connect_timeout=0.25)

    def reset(self) -> None:
        with self._lock:
            self.hits.clear()

    def _sweep(self, now: float) -> None:
        """Drop keys with no recent hits so the dict cannot grow forever (called with the lock held)."""
        if now - self._last_sweep < 60:
            return
        self._last_sweep = now
        for k in [k for k, q in self.hits.items() if not q or now - q[-1] > self.per]:
            del self.hits[k]

    def _over(self, key: str) -> bool:
        if self._redis is not None and time.monotonic() >= self._redis_down_until:
            try:  # fixed window
                rkey = f"rl:{self.name}:{key}:{int(time.time() // self.per)}"
                n = self._redis.incr(rkey)
                if n == 1:
                    self._redis.expire(rkey, self.per)
                return n > self.max
            except Exception:
                self._redis_down_until = time.monotonic() + 30  # skip Redis for 30 s instead of waiting on it
        now = time.monotonic()
        with self._lock:
            self._sweep(now)
            q = self.hits.setdefault(key, deque())
            while q and now - q[0] > self.per:
                q.popleft()
            if len(q) >= self.max:
                return True
            q.append(now)
            return False

    def hit(self, key: str) -> None:
        if self._over(key):
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many requests, try again shortly")

    def __call__(self, request: Request) -> None:
        if not self.by_ip:
            return
        s = self.settings
        self.hit(client_ip(request, s.behind_proxy, s.proxy_hops, s.client_ip_header))
