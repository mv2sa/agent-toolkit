from app.services.reporting.service import Service
from app.core.logging import legacy_log

def run(ctx, key, amount):
    legacy_log(ctx, "job.reporting")
    return Service().process(ctx, key, amount)
