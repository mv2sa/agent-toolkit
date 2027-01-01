"""Uploads."""


def upload(send, limit):
    for attempt in range(limit + 1):
        try:
            return send()
        except ConnectionError:
            if attempt == limit:
                raise
