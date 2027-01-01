"""Prices and discounts."""


class Prices:
    def __init__(self, source):
        self.source = source
        self._prices = {}
        self._discounts = {}

    def price(self, product, currency):
        if product not in self._prices:
            self._prices[product] = self.source.price(product, currency)
        return self._prices[product]

    def set_price(self, product, currency, value):
        self.source.set_price(product, currency, value)

    def discount(self, product, customer):
        if product not in self._discounts:
            self._discounts[product] = self.source.discount(product, customer)
        return self._discounts[product]
