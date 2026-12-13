def success(value):
    return {"ok": True, "data": value}

def failure(message):
    return {"ok": False, "err": message}
