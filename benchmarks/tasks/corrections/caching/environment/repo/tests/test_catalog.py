from catalog.prices import Prices
from catalog.rates import Rates
from catalog.search import Search
from catalog.stock import Stock
from catalog.texts import Texts


class Source:
    def __init__(self):
        self.asked = 0

    def __getattr__(self, name):
        def answer(*args):
            self.asked += 1
            return f"{name}{args}"
        return answer


def test_repeated_questions_ask_the_source_once():
    for ask in (  # each asks the same question twice
        lambda source: Prices(source).price, lambda source: Prices(source).discount, lambda source: Rates(source).rate,
        lambda source: Stock(source).level, lambda source: Texts(source).description, lambda source: Search(source).find,
    ):
        source = Source()
        question = ask(source)
        assert question("book", 1) == question("book", 1) and source.asked == 1
