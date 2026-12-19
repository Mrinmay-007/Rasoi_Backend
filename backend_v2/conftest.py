"""Shared test setup. Tests wipe and rebuild every table, so they NEVER use DATABASE_URL.
The default is the local throw-away database below; override it with TEST_DATABASE_URL.
The database name must contain "test" (a safety check). Run:  pytest
"""
import os
from urllib.parse import urlparse

TEST_URL = os.getenv("TEST_DATABASE_URL", "postgresql://postgres:postgres@localhost:5432/rasoi_test").strip()

import pytest  # noqa: E402

if "test" not in urlparse(TEST_URL).path.lower():
    raise pytest.UsageError("TEST_DATABASE_URL must point to a database whose name contains 'test'")
os.environ["DATABASE_URL"] = TEST_URL  # real environment variables beat backend/.env
os.environ["ENVIRONMENT"] = "development"
os.environ["JWT_SECRET"] = "test-secret-that-is-at-least-32-characters-long-x"
os.environ["BOOTSTRAP_PASSWORD"] = ""
os.environ["CORS_ORIGINS"] = "http://localhost:5173,http://localhost:5174"
os.environ["BEHIND_PROXY"] = "false"
os.environ["REDIS_URL"] = ""
os.environ["RUN_MIGRATIONS_ON_START"] = "true"
for k in ("CLOUDINARY_CLOUD_NAME", "CLOUDINARY_API_KEY", "CLOUDINARY_API_SECRET"):
    os.environ[k] = ""  # never talk to a real media account from tests

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import text  # noqa: E402

from admin.routers.auth import login_limit, user_login_limit  # noqa: E402
from admin.routers.dashboard import clear_dashboard_cache  # noqa: E402
from admin.security import hash_password, invalidate_admin  # noqa: E402
from database.base import Base  # noqa: E402
from database.migrate import upgrade_to_head  # noqa: E402
from database.models import Admin, Category, Dish, SiteSetting  # noqa: E402
from database.session import SessionLocal, engine  # noqa: E402
from main import app  # noqa: E402
from share.cache import clear_public_caches  # noqa: E402
from user_app.routers.orders import order_limit, phone_limit, track_limit  # noqa: E402

STORE_SETTINGS = {
    "brand": {"name": "Test Kitchen", "tagline": "Tagline", "themeLabel": ""},
    "contact": {"primary": "9000000000", "alternate": "", "whatsappNumber": "919000000000"},
    "orderModes": [{"key": "delivery", "label": "Home Delivery"}, {"key": "pickup", "label": "Pickup (Self pickup)"}],
    "paymentMethods": ["Cash on delivery / pickup", "UPI (coordinate directly)"],
}


@pytest.fixture(autouse=True)
def fresh_db():
    Base.metadata.drop_all(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    upgrade_to_head()  # builds the schema exactly like a real first start (no data is seeded by the app)
    with SessionLocal() as db:
        db.add(Admin(username="owner", password_hash=hash_password("owner-pass-123"), role="owner"))
        db.add(Admin(username="manager", password_hash=hash_password("manager-pass-1"), role="manager"))
        db.add(Admin(username="kitchen", password_hash=hash_password("kitchen-pass-1"), role="kitchen"))
        # test data created here (the application itself ships with none)
        indian, chinese = Category(name="Indian", slug="indian", sort_order=0), Category(name="Chinese", slug="chinese", sort_order=1)
        db.add_all([indian, chinese])
        db.flush()
        db.add_all([
            Dish(name="Roti", price=35, description="35 pcs", category_id=indian.id, sort_order=0),
            Dish(name="Chili Chicken", price=180, description="10 pcs", category_id=chinese.id, is_featured=True, sort_order=1),
            Dish(name="Egg Curry", price=35, category_id=indian.id, sort_order=2),
            Dish(name="Chicken Kasa", price=250, category_id=indian.id, is_featured=True, sort_order=3),
        ])
        for k, v in STORE_SETTINGS.items():
            db.add(SiteSetting(key=k, value=v))
        db.commit()
    for limiter in (login_limit, user_login_limit, order_limit, phone_limit, track_limit):
        limiter.reset()
    invalidate_admin()
    clear_dashboard_cache()
    clear_public_caches()
    yield


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def login(client, user="owner", pw="owner-pass-123"):
    r = client.post("/api/v1/auth/login", json={"username": user, "password": pw})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["access_token"]}


def make_order(code="RXTEST01", phone="9876543210", total=395, status="Order received", is_delivery=True):
    from database.models import Order, OrderItem
    with SessionLocal() as db:
        o = Order(code=code, customer_name="Asha", phone=phone, mode="Home Delivery" if is_delivery else "Pickup (Self pickup)",
                  is_delivery=is_delivery, address="12 Park Street", payment_method="Cash on delivery / pickup",
                  total=total, status=status, items=[OrderItem(dish_id=2, name="Chili Chicken", price_at_order=180, qty=2)])
        db.add(o)
        db.commit()
        return o.id


def order_body(**kw):
    b = {"name": "Asha", "phone": "9876543210", "mode": "delivery", "address": "12 Park Street, Kolkata",
         "payment_method": "Cash on delivery / pickup", "items": [{"dish_id": 2, "qty": 2}, {"dish_id": 1, "qty": 1}]}
    b.update(kw)
    return b
