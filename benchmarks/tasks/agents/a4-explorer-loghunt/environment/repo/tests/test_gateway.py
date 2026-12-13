from services.gateway_ingress import handle_request
from services.order_dispatcher import reset_store


def test_single_request():
    reset_store()
    r = handle_request("ord-1", "k-1")
    assert r["order_id"] == "ord-1"
