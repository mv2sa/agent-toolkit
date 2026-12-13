from app.services.inventory.service import Service
from app.core.logging import legacy_log

def run(ctx, key, amount):
    legacy_log(ctx, "job.inventory")
    return Service().process(ctx, key, amount)
