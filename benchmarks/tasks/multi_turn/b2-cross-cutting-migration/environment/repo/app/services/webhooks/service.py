from app.core.logging import legacy_log
from app.core.errors import success, failure
from .repo import Repository
from .validators import validate
from app.services.auth.service import Service as AuthService

class Service:
    def __init__(self):
        self.repo = Repository()
        self.auth = AuthService()

    def process(self, ctx, key, amount):
        legacy_log(ctx, "webhooks.process")
        if not validate(key, amount):
            return failure("invalid input")
        result = self.auth.process(ctx, key, amount)
        if not result["ok"]:
            return result
        record = self.repo.save(key, amount)
        return success({"service": "webhooks", "key": record.key, "amount": record.amount})
