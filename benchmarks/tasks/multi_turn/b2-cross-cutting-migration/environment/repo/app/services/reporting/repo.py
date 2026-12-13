from .models import ReportingRecord

class Repository:
    def __init__(self):
        self.records = {}

    def save(self, key, amount):
        record = ReportingRecord(key, amount)
        self.records[key] = record
        return record
