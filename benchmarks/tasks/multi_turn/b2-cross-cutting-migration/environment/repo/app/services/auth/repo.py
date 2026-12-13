from .models import AuthRecord

class Repository:
    def __init__(self):
        self.records = {}

    def save(self, key, amount):
        record = AuthRecord(key, amount)
        self.records[key] = record
        return record
