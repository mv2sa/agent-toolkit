from dataclasses import dataclass
@dataclass(frozen=True)
class Account:
    tenant_id: str
    account_id: str
