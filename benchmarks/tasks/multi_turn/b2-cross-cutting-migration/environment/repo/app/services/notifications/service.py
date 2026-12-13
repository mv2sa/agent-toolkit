from app.core.logging import legacy_log
from app.core.errors import success, failure
from .repo import Repository
from .validators import validate

class Service:
    def __init__(self):
        self.repo = Repository()

    def process(self, ctx, key, amount):
        legacy_log(ctx, "notifications.process")
        if not validate(key, amount):
            return failure("invalid input")
        record = self.repo.save(key, amount)
        return success({"service": "notifications", "key": record.key, "amount": record.amount})
