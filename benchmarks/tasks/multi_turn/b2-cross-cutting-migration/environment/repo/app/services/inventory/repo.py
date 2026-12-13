from .models import InventoryRecord

class Repository:
    def __init__(self):
        self.records = {}

    def save(self, key, amount):
        record = InventoryRecord(key, amount)
        self.records[key] = record
        return record
