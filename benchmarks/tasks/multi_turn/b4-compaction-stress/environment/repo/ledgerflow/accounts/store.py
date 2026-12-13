"""Tenant-scoped in-memory account balances."""
from ..core.validation import require_id
class AccountStore:
    def __init__(self):
        self._balances = {}
    def apply(self, tenant_id, account_id, delta):
        require_id(tenant_id, "tenant_id")
        require_id(account_id, "account_id")
        key = (tenant_id, account_id)
        self._balances[key] = self._balances.get(key, 0.0) + float(delta)
        return self._balances[key]
    def balance(self, tenant_id, account_id):
        return self._balances.get((tenant_id, account_id), 0.0)
    def snapshot(self, tenant_id):
        return {account: value for (tenant, account), value in self._balances.items() if tenant == tenant_id}
