from app.services.orders.service import Service
from app.core.logging import legacy_log

def handle(ctx, key, amount):
    legacy_log(ctx, "handler.orders")
    return Service().process(ctx, key, amount)
