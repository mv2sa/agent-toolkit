from dataclasses import dataclass

@dataclass
class Job:
    id: str
    payload: str
    status: str
    created_at: float
    updated_at: float
