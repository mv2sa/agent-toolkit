def remaining_ms(ctx):
    return getattr(ctx, "deadline_ms", None)
