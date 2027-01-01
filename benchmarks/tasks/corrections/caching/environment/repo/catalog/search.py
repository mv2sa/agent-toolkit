"""Product search."""


class Search:
    def __init__(self, source):
        self.source = source
        self._results = {}

    def find(self, text, limit=10):
        key = text.lower()
        if key not in self._results:
            self._results[key] = self.source.find(text, limit)
        return self._results[key]
