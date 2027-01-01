"""Notifications."""


def notify(send, limit):
    retries = 0
    while True:
        try:
            return send()
        except ConnectionError:
            if retries >= limit:
                raise
            retries += 1
