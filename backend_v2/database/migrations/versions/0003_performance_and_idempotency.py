"""Faster order search and a safer idempotency key.

* pg_trgm indexes make ILIKE '%text%' search on code / name / phone use an index instead of reading every row
* a partial index on live (not archived) orders, which is what every list and the dashboard read
* orders.payload_hash: fingerprint of the cart that used an idempotency key, so reusing a key with a different cart is refused

Revision ID: 0003
Revises: 0002
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("orders", sa.Column("payload_hash", sa.String(64), nullable=True))
    if op.get_bind().dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
        for col in ("code", "customer_name", "phone"):
            op.execute(f"CREATE INDEX IF NOT EXISTS ix_orders_{col}_trgm ON orders USING gin ({col} gin_trgm_ops)")
    else:
        for col in ("code", "customer_name", "phone"):
            op.execute(f"CREATE INDEX IF NOT EXISTS ix_orders_{col} ON orders ({col})")
    op.execute("CREATE INDEX IF NOT EXISTS ix_orders_live_created ON orders (created_at) WHERE archived_at IS NULL")
    op.execute("CREATE INDEX IF NOT EXISTS ix_order_items_dish_id ON order_items (dish_id)")


def downgrade() -> None:
    for name in ("ix_order_items_dish_id", "ix_orders_live_created", "ix_orders_phone_trgm",
                 "ix_orders_customer_name_trgm", "ix_orders_code_trgm"):
        op.execute(f"DROP INDEX IF EXISTS {name}")
    op.drop_column("orders", "payload_hash")
