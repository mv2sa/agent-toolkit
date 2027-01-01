"""Removing temporary data."""


def cleanup(remove):
    while True:
        try:
            return remove()
        except ConnectionError:
            continue
