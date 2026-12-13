def total_balance(store, tenant_id):
    return sum(store.snapshot(tenant_id).values())
