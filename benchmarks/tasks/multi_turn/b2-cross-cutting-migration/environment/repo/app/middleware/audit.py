from app.core.logging import legacy_log

def audit(ctx, action):
    return legacy_log(ctx, action)
