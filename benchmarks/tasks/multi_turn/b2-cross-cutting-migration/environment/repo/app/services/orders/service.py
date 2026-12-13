from app.core.logging import legacy_log
from app.core.errors import success, failure
from .repo import Repository
from .validators import validate
from app.services.inventory.service import Service as InventoryService
from app.services.billing.service import Service as BillingService

class Service:
    def __init__(self):
        self.repo = Repository()
        self.inventory = InventoryService()
        self.billing = BillingService()

    def process(self, ctx, key, amount):
        legacy_log(ctx, "orders.process")
        if not validate(key, amount):
            return failure("invalid input")
        result = self.inventory.process(ctx, key, amount)
        if not result["ok"]:
            return result
        result = self.billing.process(ctx, key, amount)
        if not result["ok"]:
            return result
        record = self.repo.save(key, amount)
        return success({"service": "orders", "key": record.key, "amount": record.amount})
