"""Mock OMOS queues extension service with planted bug."""
def normalize_queue(models: list[str]) -> list[str]:
    # BUG: fails to deduplicate while preserving order and keeps blank strings!
    return list(models)
