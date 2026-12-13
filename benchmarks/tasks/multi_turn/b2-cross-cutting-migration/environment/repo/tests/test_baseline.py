import importlib
import pytest
from app.core.context import LegacyContext

@pytest.mark.parametrize("name", ["billing", "orders", "inventory", "shipping", "auth", "notifications", "reporting", "webhooks"])
def test_service(name):
    service = importlib.import_module(f"app.services.{name}.service").Service()
    ctx = LegacyContext("user", "trace")
    assert service.process(ctx, "item", 2)["data"]["service"] == name
    assert service.process(ctx, "", 2) == {"ok": False, "err": "invalid input"}
