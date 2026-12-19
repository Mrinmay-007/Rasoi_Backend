"""Dish categories (the tables come from the first revision). Nothing is seeded any more: the menu, categories
and site content are created by the owner in the admin panel, so no data is hard-coded in the application.

This revision used to import application code to load a starter menu. It is now self-contained and does nothing,
so changing the application can never change what an old migration does. Databases that already ran it keep
their data untouched.

Revision ID: 0002
Revises: 94c1f26c69f2
"""
revision = "0002"
down_revision = "94c1f26c69f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
