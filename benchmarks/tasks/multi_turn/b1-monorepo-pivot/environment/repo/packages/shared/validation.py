def validate_payload(payload):
    if not isinstance(payload, str):
        raise ValueError("payload must be a string")
    return payload
