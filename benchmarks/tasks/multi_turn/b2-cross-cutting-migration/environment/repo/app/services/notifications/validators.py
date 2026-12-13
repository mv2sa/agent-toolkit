def validate(key, amount):
    return isinstance(key, str) and bool(key) and isinstance(amount, int) and not isinstance(amount, bool) and amount >= 0
