from .models import OrdersRecord

class Repository:
    def __init__(self):
        self.records = {}

    def save(self, key, amount):
        record = OrdersRecord(key, amount)
        self.records[key] = record
        return record
