from app.services.notifications.service import Service
from app.core.logging import legacy_log

def run(ctx, key, amount):
    legacy_log(ctx, "job.notifications")
    return Service().process(ctx, key, amount)
