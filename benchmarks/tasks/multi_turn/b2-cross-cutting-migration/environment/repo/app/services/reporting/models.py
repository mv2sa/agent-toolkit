from dataclasses import dataclass

@dataclass(frozen=True)
class ReportingRecord:
    key: str
    amount: int
