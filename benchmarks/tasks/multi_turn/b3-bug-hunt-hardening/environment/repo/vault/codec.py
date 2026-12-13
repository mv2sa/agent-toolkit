import hashlib
import json
import unicodedata

def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

def checksum(value):
    return hashlib.sha256(encode(value)).hexdigest()

def normalize(value):
    if isinstance(value, str): return unicodedata.normalize("NFC", value)
    if isinstance(value, list): return [normalize(x) for x in value]
    if isinstance(value, dict): return {normalize(k): normalize(v) for k, v in value.items()}
    return value
