"""Journal record types."""
from dataclasses import dataclass
@dataclass(frozen=True)
class Posting:
    account_id: str
    debit: float = 0.0
    credit: float = 0.0
@dataclass(frozen=True)
class Transaction:
    tenant_id: str
    tx_id: str
    postings: tuple[Posting, ...]
