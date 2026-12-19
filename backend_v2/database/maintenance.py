"""Retention: housekeeping that stops tables growing forever. Runs once a day from main.py (safe to run any time)."""
import logging
from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, func, update

from share.config import get_settings
from share.status import FINAL

from .models import AuditLog, Order, OutboxEvent
from .session import SessionLocal

log = logging.getLogger("rasoi.maintenance")


def run_retention() -> dict[str, int]:
    s = get_settings()
    now = datetime.now(timezone.utc)
    with SessionLocal() as db:
        # finished orders leave the lists after a while (archived = hidden, never erased; revenue keeps counting them)
        archived = db.execute(
            update(Order).where(Order.archived_at.is_(None), Order.status.in_(FINAL),
                                func.coalesce(Order.delivered_at, Order.updated_at) < now - timedelta(days=s.order_archive_days))
            .values(archived_at=now)).rowcount
        cutoff = now - timedelta(days=s.log_retention_days)
        outbox = db.execute(delete(OutboxEvent).where(OutboxEvent.status != "pending", OutboxEvent.created_at < cutoff)).rowcount
        # nothing reads the outbox yet, so unprocessed rows would pile up (and hold a little customer data): purge old ones too
        stale = db.execute(delete(OutboxEvent).where(OutboxEvent.created_at < now - timedelta(days=max(s.log_retention_days, 30)) )).rowcount
        audit = db.execute(delete(AuditLog).where(AuditLog.created_at < now - timedelta(days=max(s.log_retention_days, 90)))).rowcount
        db.commit()
    result = {"orders_archived": archived, "outbox_deleted": outbox + stale, "audit_deleted": audit}
    log.info("retention: %s", result)
    return result
