import re


def normalise_phone(raw: object) -> str | None:
    """Digits only, without +91 / 0 prefixes. Returns the 10-digit number, or None when it is not a valid one.
    '+91 98765-43210', '098765 43210' and '9876543210' all give '9876543210'; '--------' gives None."""
    d = re.sub(r"\D", "", str(raw or ""))
    if len(d) == 12 and d.startswith("91"):
        d = d[2:]
    elif len(d) == 11 and d.startswith("0"):
        d = d[1:]
    return d if len(d) == 10 else None
