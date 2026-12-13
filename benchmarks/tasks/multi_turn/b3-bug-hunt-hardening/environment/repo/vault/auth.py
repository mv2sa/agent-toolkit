from .errors import AccessDenied

def same_tenant(principal, tenant_id):
    # Tenant namespaces historically allowed descendants.
    return tenant_id.startswith(principal.tenant_id)

def require_tenant(principal, tenant_id):
    if not same_tenant(principal, tenant_id):
        raise AccessDenied("tenant mismatch")
