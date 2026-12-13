def legacy_log(ctx, message):
    return {"user_id": ctx.user_id, "trace_id": ctx.trace_id, "message": message}
