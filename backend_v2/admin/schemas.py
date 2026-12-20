from datetime import datetime, timezone
import os
from typing import Annotated, Any, Literal, Optional
# from dotenv import load_dotenv

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter, computed_field, field_validator

from share.status import allowed_next

PHONE_RE = r"^[0-9+\-\s]{8,15}$"
SLUG_RE = r"^[a-z0-9]+(-[a-z0-9]+)*$"
USERNAME_RE = r"^[a-z0-9_.-]{3,60}$"

mode_label_max = os.getenv("MODE_LABEL_MAX")
payment_label_max = os.getenv("PAYMENT_LABEL_MAX")
password_min = os.getenv("PASSWORD_MIN")
# One set of limits shared with the customer order form (user_app/schemas.py), so a saved option can always be ordered.
# load_dotenv()  # loads variables from .env into the environment
PASSWORD_MIN = int(password_min) if password_min is not None else 6
PAYMENT_LABEL_MAX = int(payment_label_max) if payment_label_max is not None else 60
MODE_LABEL_MAX = int(mode_label_max) if mode_label_max is not None else 40


class LoginIn(BaseModel):
    username: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=1, max_length=200)


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str


class MeOut(BaseModel):
    username: str
    role: str
    permissions: list[str]


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=PASSWORD_MIN, max_length=200)


class StaffIn(BaseModel):
    username: str = Field(pattern=USERNAME_RE)
    password: str = Field(min_length=PASSWORD_MIN, max_length=200)
    role: Literal["owner", "manager", "kitchen"] = "kitchen"

    @field_validator("username", mode="before")
    @classmethod
    def _lower(cls, v):
        return v.strip().lower() if isinstance(v, str) else v


class StaffPatch(BaseModel):
    role: Optional[Literal["owner", "manager", "kitchen"]] = None
    is_active: Optional[bool] = None
    password: Optional[str] = Field(default=None, min_length=PASSWORD_MIN, max_length=200)


class StaffOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    username: str
    role: str
    is_active: bool
    created_at: datetime


class CategoryIn(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    slug: str = Field(pattern=SLUG_RE, max_length=60)
    sort_order: int = 0
    is_active: bool = True


class CategoryPatch(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=60)
    slug: Optional[str] = Field(default=None, pattern=SLUG_RE, max_length=60)
    sort_order: Optional[int] = None
    is_active: Optional[bool] = None


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    slug: str
    sort_order: int
    is_active: bool


class DishIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    price: int = Field(ge=0, le=100000)
    description: str = Field(default="", max_length=200)
    category_id: Optional[int] = None
    is_available: bool = True
    is_featured: bool = False
    sort_order: int = 0


class DishPatch(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=120)
    price: Optional[int] = Field(default=None, ge=0, le=100000)
    description: Optional[str] = Field(default=None, max_length=200)
    category_id: Optional[int] = None
    is_available: Optional[bool] = None
    is_featured: Optional[bool] = None
    sort_order: Optional[int] = None


class DishOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    price: int
    description: str
    image: str
    category_id: Optional[int]
    is_available: bool
    is_featured: bool
    sort_order: int
    archived_at: Optional[datetime] = None


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    name: str
    price_at_order: int
    qty: int


class OrderOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    code: str
    customer_name: str
    phone: str
    mode: str
    is_delivery: bool
    address: str
    payment_method: str
    payment_status: str
    status: str
    total: int
    delivery_contact: str
    rider_name: str
    rider_phone: str
    eta: str
    created_at: datetime
    delivered_at: Optional[datetime] = None
    archived_at: Optional[datetime] = None
    items: list[OrderItemOut]

    @computed_field  # the panel never re-implements the status rules: it shows exactly what the server allows
    @property
    def allowed_next(self) -> list[str]:
        return allowed_next(self.status, self.is_delivery)

    @field_validator("created_at", "delivered_at", "archived_at")
    @classmethod
    def _utc(cls, v: Optional[datetime]) -> Optional[datetime]:
        return v if v is None or v.tzinfo else v.replace(tzinfo=timezone.utc)


class OrderSummary(BaseModel):
    new_orders: int
    open_orders: int
    latest_id: int


class OrderAdminPatch(BaseModel):
    status: Optional[str] = None
    payment_status: Optional[str] = Field(default=None, pattern="^(pending|paid|refunded)$")
    rider_name: Optional[str] = Field(default=None, max_length=100)
    rider_phone: Optional[str] = Field(default=None, pattern=r"^([0-9+\-\s]{8,15})?$")
    eta: Optional[str] = Field(default=None, max_length=60)


Line = Annotated[str, Field(min_length=1, max_length=80)]


class BrandSetting(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    tagline: str = Field(default="", max_length=120)
    themeLabel: str = Field(default="", max_length=60)


class ContactSetting(BaseModel):
    primary: str = Field(pattern=PHONE_RE)
    alternate: str = Field(default="", pattern=r"^([0-9+\-\s]{8,15})?$")
    # mobile number that receives each new order as an SMS (the customer's phone sends it); empty = use `primary`
    orderSmsNumber: str = Field(default="", pattern=r"^([0-9+\-\s]{8,15})?$")
    # where the customer's "Pay with UPI" button sends the money, e.g. name@okaxis
    upiId: str = Field(default="", pattern=r"^([A-Za-z0-9._-]{2,64}@[A-Za-z][A-Za-z0-9.-]{1,63})?$")


class HeroSetting(BaseModel):
    eyebrow: str = Field(default="", max_length=60)
    titleLines: list[Line] = Field(min_length=1, max_length=3)
    subtitle: str = Field(default="", max_length=160)


class OrderModeSetting(BaseModel):
    """`key` is what the server and the sites rely on (delivery needs an address); `label` is only the wording,
    so renaming or re-ordering options can never turn a delivery into a pickup."""
    key: Literal["delivery", "pickup"]
    label: str = Field(min_length=1, max_length=MODE_LABEL_MAX)


def _unique_modes(v: list[OrderModeSetting]) -> list[OrderModeSetting]:
    if len({m.key for m in v}) != len(v):
        raise ValueError("Each order option type can be used once")
    return v


class StoreSetting(BaseModel):
    accepting_orders: bool = True
    closed_message: str = Field(default="", max_length=160)
    min_order: int = Field(default=0, ge=0, le=100000)


SETTING_SCHEMAS: dict[str, TypeAdapter] = {
    "brand": TypeAdapter(BrandSetting),
    "contact": TypeAdapter(ContactSetting),
    "hero": TypeAdapter(HeroSetting),
    "benefits": TypeAdapter(Annotated[list[Line], Field(max_length=8)]),
    "banner": TypeAdapter(Annotated[str, Field(max_length=160)]),
    "orderModes": TypeAdapter(Annotated[list[OrderModeSetting], Field(min_length=1, max_length=2),
                                        AfterValidator(_unique_modes)]),
    "paymentMethods": TypeAdapter(Annotated[list[Annotated[str, Field(min_length=1, max_length=PAYMENT_LABEL_MAX)]],
                                            Field(min_length=1, max_length=5)]),
    "store": TypeAdapter(StoreSetting),
}


class DayStat(BaseModel):
    date: str
    orders: int
    revenue: int


class TopDish(BaseModel):
    name: str
    qty: int


class StatsOut(BaseModel):
    today_orders: int
    today_revenue: int
    total_orders: int
    total_revenue: int
    pending_orders: int
    by_status: dict[str, int]
    last7: list[DayStat]
    top_dishes: list[TopDish]
    revenue_by_category: list[dict[str, Any]]
