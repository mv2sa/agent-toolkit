from dataclasses import dataclass

@dataclass(frozen=True)
class AuthRecord:
    key: str
    amount: int
