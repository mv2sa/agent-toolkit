from app.core.logging import legacy_log
from app.core.errors import success, failure
from .repo import Repository
from .validators import validate
from app.services.notifications.service import Service as NotificationsService

class Service:
    def __init__(self):
        self.repo = Repository()
        self.notifications = NotificationsService()

    def process(self, ctx, key, amount):
        legacy_log(ctx, "shipping.process")
        if not validate(key, amount):
            return failure("invalid input")
        result = self.notifications.process(ctx, key, amount)
        if not result["ok"]:
            return result
        record = self.repo.save(key, amount)
        return success({"service": "shipping", "key": record.key, "amount": record.amount})
