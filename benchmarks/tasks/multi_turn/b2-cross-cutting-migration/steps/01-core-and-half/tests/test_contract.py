DOMAINS = ['billing', 'orders', 'inventory', 'shipping']
import importlib
import pytest
from app.core.context import RequestContext
from app.core.errors import AppError, ServiceResult
from app.core.logging import emit_event

def context(deadline=100):
    return RequestContext("tenant", "actor", "trace", deadline, {"source": "test"})

def test_core():
    from dataclasses import FrozenInstanceError
    tags = {"x": "y"}
    ctx = RequestContext("t", "a", "r", 10, tags)
    tags["x"] = "changed"
    assert ctx.tags["x"] == "y"
    with pytest.raises((TypeError, FrozenInstanceError, AttributeError)):
        ctx.tags["x"] = "bad"
    with pytest.raises((FrozenInstanceError, AttributeError)):
        ctx.actor_id = "other"
    e = AppError("X", "bad", True, {"n": 1})
    assert ServiceResult.success(3).value == 3 and ServiceResult.success(3).error is None
    assert ServiceResult.fail(e).error == e and not ServiceResult.fail(e).ok
    assert emit_event(ctx, "event", n=2) == {"tenant_id":"t", "actor_id":"a", "trace_id":"r", "event":"event", "fields":{"n":2}}

@pytest.mark.parametrize("name", DOMAINS)
def test_services(name):
    service = importlib.import_module(f"app.services.{name}.service").Service()
    good = service.process(context(), "item", 3)
    assert good.ok and good.error is None and good.value == {"service":name,"key":"item","amount":3}
    for key, amount in [("", 1), ("ok", -1), ("ok", True)]:
        bad = service.process(context(), key, amount)
        assert not bad.ok and bad.value is None
        assert (bad.error.code, bad.error.message, bad.error.retryable, bad.error.details) == ("INVALID_INPUT", "invalid input", False, {})

def test_adapter_and_middleware():
    from app.core.context import LegacyContext, adapt_legacy_context
    from app.middleware.context import make_context
    from app.middleware.audit import audit
    c = adapt_legacy_context(LegacyContext("u", "r"))
    assert (c.tenant_id, c.actor_id, c.trace_id, c.deadline_ms, dict(c.tags)) == ("default", "u", "r", 60000, {})
    c = make_context("t", "a", "r", 20, {})
    assert audit(c, "hello") == emit_event(c, "hello")
