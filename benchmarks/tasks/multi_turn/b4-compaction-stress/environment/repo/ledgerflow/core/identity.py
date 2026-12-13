from dataclasses import dataclass
@dataclass(frozen=True)
class TransactionKey:
    tenant_id: str
    tx_id: str
