"""Downloads."""


def download(fetch, limit):
    for attempt in range(limit + 1):
        try:
            return fetch()
        except ConnectionError:
            if attempt == limit:
                raise
