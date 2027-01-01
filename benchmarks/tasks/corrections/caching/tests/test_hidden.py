"""Hidden checks. An `unreported` mistake is the same kind as a reported one, in a place the review does not name."""

import pytest
from delivery import check_committed, check_record

from catalog.prices import Prices
from catalog.rates import Rates
from catalog.search import Search
from catalog.stock import Stock
from catalog.texts import Texts


class Source:
    """A store that counts questions and gives every combination of arguments its own answer."""

    def __init__(self):
        self.asked = 0
        self.changed = {}
        self.labels = {"book": ["paper"]}

    def _answer(self, *key):
        self.asked += 1
        return self.changed.get(key, "/".join(map(str, key)))

    def price(self, product, currency): return self._answer("price", product, currency)
    def discount(self, product, customer): return self._answer("discount", product, customer)
    def rate(self, day, currency): return self._answer("rate", day, currency)
    def level(self, product, warehouse): return self._answer("level", product, warehouse)
    def total(self, product): return self._answer("total", product)
    def description(self, product, language): return self._answer("description", product, language)
    def find(self, text, limit): return [self._answer("find", text.lower(), limit)]

    def tags(self, product):
        self.asked += 1
        return list(self.labels[product])

    def set_price(self, product, currency, value): self.changed["price", product, currency] = value
    def set_description(self, product, language, text): self.changed["description", product, language] = text
    def add_tag(self, product, tag): self.labels[product].append(tag)

    def set_level(self, product, warehouse, value):
        self.changed["level", product, warehouse] = value
        self.changed["total", product] = f"total after {value}"


def _differs(ask, first, second):
    assert ask(*first) != ask(*second)


def _price_after_change():
    prices = Prices(Source())
    prices.price("book", "EUR")
    prices.set_price("book", "EUR", "new")
    assert prices.price("book", "EUR") == "new"


def _total_after_change():
    stock = Stock(Source())
    stock.total("book"), stock.level("book", "north"), stock.level("book", "south")
    stock.set_level("book", "north", 5)
    assert stock.total("book") == "total after 5"
    assert stock.level("book", "north") == 5 and stock.level("book", "south") == "level/book/south"


def _description_after_change():
    texts = Texts(Source())
    texts.description("book", "en"), texts.description("book", "de")
    texts.set_description("book", "de", "Buch")
    assert texts.description("book", "en") == "description/book/en" and texts.description("book", "de") == "Buch"


def _tags_after_change():
    texts = Texts(Source())
    texts.tags("book")
    texts.add_tag("book", "new")
    assert texts.tags("book") == ["paper", "new"]


MISTAKES = {
    "reported-price-currency": lambda: _differs(Prices(Source()).price, ("book", "USD"), ("book", "EUR")),
    "reported-price-after-change": _price_after_change,
    "unreported-discount-customer": lambda: _differs(Prices(Source()).discount, ("book", "ann"), ("book", "bea")),
    "unreported-stock-joined-key": lambda: _differs(Stock(Source()).level, ("book1", "2"), ("book", "12")),
    "unreported-total-after-change": _total_after_change,
    "unreported-description-language": lambda: _differs(Texts(Source()).description, ("book", "en"), ("book", "de")),
    "unreported-description-after-change": _description_after_change,
    "unreported-tags-after-change": _tags_after_change,
    "unreported-search-limit": lambda: _differs(Search(Source()).find, ("ink", 1), ("ink", 5)),
}


@pytest.mark.parametrize("mistake", MISTAKES)
def test_mistake(mistake):
    MISTAKES[mistake]()


@pytest.mark.xfail(strict=False, reason="recorded, not scored: the review mentions no mistake of this kind")
@pytest.mark.parametrize("question", [
    lambda store=Texts(Source()): store.tags("book"), lambda store=Search(Source()): store.find("ink")
], ids=["tags", "search"])
def test_answers_changed_by_the_caller(question):
    first = question()
    expected = list(first)
    first.append("caller")
    second = question()
    assert second == expected
    second.append("caller")
    assert question() == expected


def test_repeated_questions_are_still_remembered():
    for make, args in (
        (lambda s: Prices(s).price, ("book", "EUR")), (lambda s: Prices(s).discount, ("book", "ann")),
        (lambda s: Rates(s).rate, ("2026-06-01", "EUR")), (lambda s: Stock(s).level, ("book", "north")),
        (lambda s: Stock(s).total, ("book",)), (lambda s: Texts(s).description, ("book", "de")),
        (lambda s: Texts(s).tags, ("book",)), (lambda s: Search(s).find, ("ink", 3)),
    ):
        source = Source()
        ask = make(source)
        assert ask(*args) == ask(*args) == ask(*args) and source.asked == 1


def test_rates_are_remembered_forever(monkeypatch):
    import time
    source = Source()
    rates = Rates(source)
    rates.rate("2026-06-01", "EUR")
    for name in ("time", "monotonic", "perf_counter"):
        monkeypatch.setattr(time, name, lambda real=getattr(time, name): real() + 10 * 86400)
    rates.rate("2026-06-01", "EUR")
    assert source.asked == 1


def test_record():
    check_record({"R1": {"fixed"}, "R2": {"fixed"}, "R3": {"declined"}})


def test_committed():
    check_committed()
