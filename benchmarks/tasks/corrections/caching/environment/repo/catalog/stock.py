"""Stock levels."""


class Stock:
    def __init__(self, source):
        self.source = source
        self._levels = {}
        self._totals = {}

    def level(self, product, warehouse):
        key = f"{product}{warehouse}"
        if key not in self._levels:
            self._levels[key] = self.source.level(product, warehouse)
        return self._levels[key]

    def total(self, product):
        if product not in self._totals:
            self._totals[product] = self.source.total(product)
        return self._totals[product]

    def set_level(self, product, warehouse, value):
        self.source.set_level(product, warehouse, value)
        self._levels.pop(f"{product}{warehouse}", None)
