"""Simple duration & byte formatting helpers."""

def format_seconds(seconds: float) -> str:
    if seconds < 0:
        raise ValueError("seconds must be non-negative")
    whole = int(round(seconds))
    mins, secs = divmod(whole, 60)
    if mins == 0:
        return f"{secs}s"
    return f"{mins}m {secs:02d}s"
