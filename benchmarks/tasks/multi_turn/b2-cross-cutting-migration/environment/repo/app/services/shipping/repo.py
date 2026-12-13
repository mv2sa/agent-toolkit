from .models import ShippingRecord

class Repository:
    def __init__(self):
        self.records = {}

    def save(self, key, amount):
        record = ShippingRecord(key, amount)
        self.records[key] = record
        return record
