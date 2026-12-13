from mvcc import MVCCStore


def test_basic_tx():
    s = MVCCStore({"a": 1, "b": 2})
    tx = s.begin()
    assert tx.get("a") == 1
    tx.put("a", 10)
    tx.commit()
    tx2 = s.begin()
    assert tx2.get("a") == 10
