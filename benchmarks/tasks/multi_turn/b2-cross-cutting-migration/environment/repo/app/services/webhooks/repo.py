from .models import WebhooksRecord

class Repository:
    def __init__(self):
        self.records = {}

    def save(self, key, amount):
        record = WebhooksRecord(key, amount)
        self.records[key] = record
        return record
