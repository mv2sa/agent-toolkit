"""Validation of identifiers and amounts."""
from .errors import IntegrityError
def require_id(value, name):
    if not isinstance(value, str) or not value.strip():
        raise IntegrityError(f"{name} must be a nonempty string")
    return value
def positive_amount(value):
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise IntegrityError("invalid amount") from exc
    if not 0 < number < float("inf"):
        raise IntegrityError("amount must be finite and positive")
    return number
