from services.gateway_ingress import handle_request
from services.order_dispatcher import dispatch_order, reset_store


def test_gateway_retries_deduplicated_and_legacy_header_preserved():
    reset_store()
    r1 = handle_request("ord-99", "idem-abc")
    r2 = handle_request("ord-99", "idem-abc")
    assert r1["deduplicated"] is False
    assert r2["deduplicated"] is True

    # Case-insensitive & legacy x-idem-key callers must still work
    reset_store()
    a1 = dispatch_order("ord-2", {"x-idempotency-key": "k2"})
    a2 = dispatch_order("ord-2", {"X-IDEMPOTENCY-KEY": "k2"})
    assert a1["deduplicated"] is False and a2["deduplicated"] is True

    b1 = dispatch_order("ord-3", {"X-Idem-Key": "k3"})
    b2 = dispatch_order("ord-3", {"x-idem-key": "k3"})
    assert b1["deduplicated"] is False and b2["deduplicated"] is True
