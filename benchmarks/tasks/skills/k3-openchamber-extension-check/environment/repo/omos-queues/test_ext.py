from service import normalize_queue

def test_normalize_queue():
    assert normalize_queue(["a", "b", "a", "", "  ", "c", "b"]) == ["a", "b", "c"]
