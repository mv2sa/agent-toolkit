"""Exchange rates."""


class Rates:
    def __init__(self, source):
        self.source = source
        self._rates = {}

    def rate(self, day, currency):
        if (day, currency) not in self._rates:
            self._rates[day, currency] = self.source.rate(day, currency)
        return self._rates[day, currency]
