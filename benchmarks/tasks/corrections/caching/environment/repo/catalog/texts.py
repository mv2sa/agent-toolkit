"""Descriptions and tags."""


class Texts:
    def __init__(self, source):
        self.source = source
        self._descriptions = {}
        self._tags = {}

    def description(self, product, language="en"):
        if product not in self._descriptions:
            self._descriptions[product] = self.source.description(product, language)
        return self._descriptions[product]

    def set_description(self, product, language, text):
        self.source.set_description(product, language, text)
        self._descriptions[product] = text

    def tags(self, product):
        if product not in self._tags:
            self._tags[product] = self.source.tags(product)
        return self._tags[product]

    def add_tag(self, product, tag):
        self.source.add_tag(product, tag)
