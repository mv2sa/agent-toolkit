from dataclasses import dataclass
from typing import Callable
@dataclass(frozen=True)
class SagaStep:
    name: str
    action: Callable[[], None]
    compensate: Callable[[], None]
