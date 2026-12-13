DOMAINS = ['billing', 'orders', 'inventory', 'shipping', 'auth', 'notifications', 'reporting', 'webhooks']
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

@pytest.mark.parametrize("kind,name,method", [("handlers","orders","handle"),("handlers","shipping","handle"),("handlers","auth","handle"),("handlers","webhooks","handle"),("jobs","billing","run"),("jobs","inventory","run"),("jobs","notifications","run"),("jobs","reporting","run")])
def test_entrypoints(kind, name, method):
    result = getattr(importlib.import_module(f"app.{kind}.{name}"), method)(context(), "item", 1)
    assert result.ok and result.value["service"] == name

def test_no_legacy_symbols():
    import ast
    from pathlib import Path
    forbidden = {"LegacyContext", "legacy_log", "adapt_legacy_context"}
    for path in Path("/workspace/app").rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Name): assert node.id not in forbidden, str(path)
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)): assert node.name not in forbidden, str(path)
            if isinstance(node, ast.alias): assert node.name not in forbidden, str(path)
            if isinstance(node, ast.Attribute): assert node.attr not in forbidden, str(path)

@pytest.mark.parametrize("name", DOMAINS)
def test_deadline(name):
    service = importlib.import_module(f"app.services.{name}.service").Service()
    result = service.process(context(0), "", -1)
    assert not result.ok and (result.error.code, result.error.message, result.error.retryable, result.error.details) == ("DEADLINE_EXCEEDED", "deadline exceeded", True, {})
    assert not service.repo.records

@pytest.mark.parametrize("parent,child", [("orders","inventory"),("orders","billing"),("shipping","notifications"),("reporting","orders"),("webhooks","auth")])
def test_propagation(parent, child):
    service = importlib.import_module(f"app.services.{parent}.service").Service()
    ctx = context()
    error = AppError("ROOT", "downstream", True, {"source": child})
    class Stub:
        def process(self, received, key, amount):
            assert received is ctx
            return ServiceResult.fail(error)
    setattr(service, child, Stub())
    result = service.process(ctx, "key", 1)
    assert not result.ok and result.error is error and not service.repo.records
