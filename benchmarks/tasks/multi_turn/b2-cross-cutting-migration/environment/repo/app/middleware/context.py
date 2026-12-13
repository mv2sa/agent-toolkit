from app.core.context import LegacyContext

def make_context(user_id, trace_id):
    return LegacyContext(user_id, trace_id)
