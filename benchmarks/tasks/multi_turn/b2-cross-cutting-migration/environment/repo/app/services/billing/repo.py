from .models import BillingRecord

class Repository:
    def __init__(self):
        self.records = {}

    def save(self, key, amount):
        record = BillingRecord(key, amount)
        self.records[key] = record
        return record
