from datetime import datetime, timezone
from typing import Any

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from share.status import OrderStatus

from .base import Base

Json = JSON().with_variant(JSONB(), "postgresql")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ts(**kw):
    return mapped_column(DateTime(timezone=True), **kw)


class Admin(Base):
    __tablename__ = "admins"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    username: Mapped[str] = mapped_column(String(60), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20), default="kitchen")  # owner | manager | kitchen
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    token_version: Mapped[int] = mapped_column(Integer, default=0)  # bump to revoke every issued token
    created_at: Mapped[datetime] = _ts(default=utcnow)
    __table_args__ = (CheckConstraint("role IN ('owner','manager','kitchen')", name="ck_admin_role"),)


class Category(Base):
    """Dish category shown as filter chips on the customer menu (Indian, Chinese, Snacks...)."""
    __tablename__ = "categories"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(60), unique=True)
    slug: Mapped[str] = mapped_column(String(60), unique=True)
    emoji: Mapped[str] = mapped_column(String(16), default="")  # unused: the sites draw icons instead
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

    dishes: Mapped[list["Dish"]] = relationship(back_populates="category")


class Dish(Base):
    __tablename__ = "dishes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    category_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id", ondelete="SET NULL"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120))
    price: Mapped[int] = mapped_column(Integer)  # whole rupees (see docs: money)
    description: Mapped[str] = mapped_column(String(200), default="")
    emoji: Mapped[str] = mapped_column(String(16), default="")  # unused: the sites draw icons instead
    image: Mapped[str] = mapped_column(String(300), default="")
    is_available: Mapped[bool] = mapped_column(Boolean, default=True)
    is_featured: Mapped[bool] = mapped_column(Boolean, default=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0)
    archived_at: Mapped[datetime | None] = _ts(nullable=True)  # archived dishes vanish from menus but old orders keep working

    category: Mapped[Category | None] = relationship(back_populates="dishes", lazy="select")
    __table_args__ = (
        CheckConstraint("price >= 0", name="ck_dish_price"),
        Index("ix_dishes_menu", "is_available", "sort_order"),
    )


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    code: Mapped[str] = mapped_column(String(12), unique=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    payload_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)  # fingerprint of the cart that used the key
    customer_name: Mapped[str] = mapped_column(String(100))
    phone: Mapped[str] = mapped_column(String(15), index=True)
    mode: Mapped[str] = mapped_column(String(40))
    is_delivery: Mapped[bool] = mapped_column(Boolean, default=True)  # snapshot: decides which status path is valid
    address: Mapped[str] = mapped_column(Text, default="")
    payment_method: Mapped[str] = mapped_column(String(60))
    payment_status: Mapped[str] = mapped_column(String(20), default="pending")
    status: Mapped[str] = mapped_column(String(30), default=OrderStatus.RECEIVED.value)
    total: Mapped[int] = mapped_column(Integer)
    delivery_contact: Mapped[str] = mapped_column(String(15), default="")
    rider_name: Mapped[str] = mapped_column(String(100), default="")
    rider_phone: Mapped[str] = mapped_column(String(15), default="")
    eta: Mapped[str] = mapped_column(String(60), default="")
    created_at: Mapped[datetime] = _ts(default=utcnow)
    updated_at: Mapped[datetime] = _ts(default=utcnow, onupdate=utcnow)
    delivered_at: Mapped[datetime | None] = _ts(nullable=True)
    archived_at: Mapped[datetime | None] = _ts(nullable=True)  # retention = archive, never hard delete

    items: Mapped[list["OrderItem"]] = relationship(back_populates="order", cascade="all, delete-orphan", lazy="selectin")
    __table_args__ = (
        CheckConstraint("total >= 0", name="ck_order_total"),
        CheckConstraint("payment_status IN ('pending','paid','refunded')", name="ck_order_payment_status"),
        Index("ix_orders_created_at", "created_at"),
        Index("ix_orders_status_created", "status", "created_at"),
        Index(
            "ix_orders_live_created",
            "created_at",
            sqlite_where=text("archived_at IS NULL"),
            postgresql_where=text("archived_at IS NULL"),
        ),
    )


class OrderItem(Base):
    __tablename__ = "order_items"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    dish_id: Mapped[int | None] = mapped_column(ForeignKey("dishes.id", ondelete="SET NULL"), nullable=True, index=True)
    name: Mapped[str] = mapped_column(String(120))  # snapshot
    price_at_order: Mapped[int] = mapped_column(Integer)  # snapshot
    qty: Mapped[int] = mapped_column(Integer)

    order: Mapped[Order] = relationship(back_populates="items")
    __table_args__ = (
        CheckConstraint("qty > 0", name="ck_item_qty"),
        CheckConstraint("price_at_order >= 0", name="ck_item_price"),
    )


class OrderStatusHistory(Base):
    __tablename__ = "order_status_history"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), index=True)
    old_status: Mapped[str | None] = mapped_column(String(30), nullable=True)
    new_status: Mapped[str] = mapped_column(String(30))
    changed_by: Mapped[str] = mapped_column(String(60))  # admin username, or "customer"
    note: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = _ts(default=utcnow)


class SiteSetting(Base):
    __tablename__ = "site_settings"
    key: Mapped[str] = mapped_column(String(40), primary_key=True)
    value: Mapped[Any] = mapped_column(Json)
    updated_at: Mapped[datetime] = _ts(default=utcnow, onupdate=utcnow)


class OutboxEvent(Base):
    """Written in the same transaction as the business change."""
    __tablename__ = "outbox_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    event_type: Mapped[str] = mapped_column(String(40))
    aggregate_id: Mapped[str] = mapped_column(String(40))
    payload: Mapped[Any] = mapped_column(Json)
    status: Mapped[str] = mapped_column(String(10), default="pending")  # pending | done | dead (needs a human)
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime] = _ts(default=utcnow)
    last_error: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = _ts(default=utcnow)
    processed_at: Mapped[datetime | None] = _ts(nullable=True)
    __table_args__ = (Index("ix_outbox_due", "status", "next_attempt_at"),)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    actor: Mapped[str] = mapped_column(String(60))
    action: Mapped[str] = mapped_column(String(60))
    resource_type: Mapped[str] = mapped_column(String(40))
    resource_id: Mapped[str] = mapped_column(String(40), default="")
    meta: Mapped[Any] = mapped_column(Json, default=dict)  # never put secrets or personal data here
    created_at: Mapped[datetime] = _ts(default=utcnow)
