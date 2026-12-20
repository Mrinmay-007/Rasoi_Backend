from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, computed_field, field_validator

from share.phone import normalise_phone
from share.status import tracking_steps

# Same limits as the admin Settings page (admin/schemas.py MODE_LABEL_MAX / PAYMENT_LABEL_MAX).
PAYMENT_LABEL_MAX = 60


class CategoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    slug: str


class OrderItemIn(BaseModel):
    dish_id: int
    qty: int = Field(ge=1, le=50)


class OrderIn(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    phone: str = Field(max_length=30)
    mode: Literal["delivery", "pickup"]  # the option's stable key, never its wording
    address: str = Field(default="", max_length=500)
    delivery_contact: str = Field(default="", max_length=30)
    payment_method: str = Field(min_length=1, max_length=PAYMENT_LABEL_MAX)
    items: list[OrderItemIn] = Field(min_length=1, max_length=30)

    @field_validator("name", "address")
    @classmethod
    def strip(cls, v: str) -> str:
        return v.strip()

    @field_validator("phone")
    @classmethod
    def valid_phone(cls, v: str) -> str:
        p = normalise_phone(v)
        if p is None:
            raise ValueError("Enter a valid 10-digit phone number")
        return p

    @field_validator("delivery_contact")
    @classmethod
    def valid_contact(cls, v: str) -> str:
        if not v.strip():
            return ""
        p = normalise_phone(v)
        if p is None:
            raise ValueError("Enter a valid 10-digit phone number")
        return p


class OrderItemOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    name: str
    price_at_order: int
    qty: int


class OrderTrackOut(BaseModel):
    """The only order shape the public ever sees: no phone, address or internal ids."""
    model_config = ConfigDict(from_attributes=True)
    code: str
    status: str
    mode: str
    is_delivery: bool
    payment_method: str
    payment_status: str
    total: int
    rider_name: str
    rider_phone: str
    eta: str
    created_at: datetime
    items: list[OrderItemOut]

    @computed_field
    @property
    def steps(self) -> list[str]:
        return tracking_steps(self.is_delivery)

    @field_validator("created_at")
    @classmethod
    def _utc(cls, v: datetime) -> datetime:
        return v if v.tzinfo else v.replace(tzinfo=timezone.utc)
