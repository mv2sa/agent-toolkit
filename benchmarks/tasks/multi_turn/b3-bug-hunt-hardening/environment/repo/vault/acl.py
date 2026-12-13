from .auth import require_tenant
from .errors import AccessDenied

def authorize(principal, tenant_id, write=False):
    require_tenant(principal, tenant_id)
    role = "writer" if write else "reader"
    if role not in principal.roles and "admin" not in principal.roles:
        raise AccessDenied("missing role: " + role)
