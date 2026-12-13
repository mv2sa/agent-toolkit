from dataclasses import dataclass, field
from typing import Any

@dataclass(frozen=True)
class Principal:
    tenant_id: str
    actor_id: str
    roles: tuple[str, ...] = ("reader", "writer")

@dataclass(frozen=True)
class Document:
    tenant_id: str
    doc_id: str
    content: str
    metadata: dict[str, Any] = field(default_factory=dict)
    version: int = 1
