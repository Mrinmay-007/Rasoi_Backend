import enum


class OrderStatus(str, enum.Enum):
    RECEIVED = "Order received"
    PREPARING = "Preparing"
    READY = "Ready for pickup"
    OUT_FOR_DELIVERY = "Out for delivery"
    DELIVERED = "Delivered"
    CANCELLED = "Cancelled"


S = OrderStatus
FINAL = (S.DELIVERED.value, S.CANCELLED.value)
# Every state that is not final can be cancelled (no-shows and refused deliveries must be closable).
_NEXT = {
    S.RECEIVED: [S.PREPARING, S.CANCELLED],
    S.PREPARING: [S.OUT_FOR_DELIVERY, S.DELIVERED, S.CANCELLED],
    S.READY: [S.OUT_FOR_DELIVERY, S.DELIVERED, S.CANCELLED],  # delivery orders go out first, pickups are handed over
    S.OUT_FOR_DELIVERY: [S.DELIVERED, S.CANCELLED],
    S.DELIVERED: [],
    S.CANCELLED: [],
}


def allowed_next(current: str, is_delivery: bool) -> list[str]:
    """Statuses an order may move to from `current`. Pickup orders never go 'Out for delivery';
    delivery orders must go out before they are delivered."""
    try:
        nxt = _NEXT[S(current)]
    except ValueError:
        return []
    out = []
    for s in nxt:
        if s is S.OUT_FOR_DELIVERY and not is_delivery:
            continue
        if s is S.DELIVERED:
            if current in (S.PREPARING.value, S.READY.value) and is_delivery:
                continue
        out.append(s.value)
    return out


def tracking_steps(is_delivery: bool) -> list[str]:
    """The steps a customer sees on the tracking page, in order (pickups skip 'Out for delivery')."""
    return [s.value for s in (S.RECEIVED, S.PREPARING, S.OUT_FOR_DELIVERY, S.DELIVERED)
            if is_delivery or s is not S.OUT_FOR_DELIVERY]
