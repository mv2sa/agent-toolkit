"""The audited client."""


class Client:
    def __init__(self, name, api_key, options=None):
        self.name = name
        self.api_key = api_key
        self.options = options or {}

    def __repr__(self):
        return f"Client(name={self.name!r}, api_key={self.api_key!r}, options={self.options!r})"
