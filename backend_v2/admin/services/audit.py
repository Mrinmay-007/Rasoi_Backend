from database.models import AuditLog
from sqlalchemy.orm import Session


def record(db: Session, actor: str, action: str, resource_type: str, resource_id: object = "", **meta) -> None:
    """Add an audit row to the current transaction (committed together with the change). Never pass secrets."""
    db.add(AuditLog(actor=actor, action=action, resource_type=resource_type, resource_id=str(resource_id), meta=meta))
