from app.services.auth.service import Service
from app.core.logging import legacy_log

def handle(ctx, key, amount):
    legacy_log(ctx, "handler.auth")
    return Service().process(ctx, key, amount)
