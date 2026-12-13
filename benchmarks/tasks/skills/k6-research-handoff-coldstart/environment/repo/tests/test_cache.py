from src.cache import TTLCache

def test_put_get():
    c = TTLCache(10.0)
    c.put("k", 1)
    assert c.get("k") == 1
