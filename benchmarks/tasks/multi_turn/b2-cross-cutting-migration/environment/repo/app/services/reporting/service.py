from app.core.logging import legacy_log
from app.core.errors import success, failure
from .repo import Repository
from .validators import validate
from app.services.orders.service import Service as OrdersService

class Service:
    def __init__(self):
        self.repo = Repository()
        self.orders = OrdersService()

    def process(self, ctx, key, amount):
        legacy_log(ctx, "reporting.process")
        if not validate(key, amount):
            return failure("invalid input")
        result = self.orders.process(ctx, key, amount)
        if not result["ok"]:
            return result
        record = self.repo.save(key, amount)
        return success({"service": "reporting", "key": record.key, "amount": record.amount})
