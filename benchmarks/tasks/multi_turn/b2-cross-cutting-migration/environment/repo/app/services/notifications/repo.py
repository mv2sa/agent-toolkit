from .models import NotificationsRecord

class Repository:
    def __init__(self):
        self.records = {}

    def save(self, key, amount):
        record = NotificationsRecord(key, amount)
        self.records[key] = record
        return record
