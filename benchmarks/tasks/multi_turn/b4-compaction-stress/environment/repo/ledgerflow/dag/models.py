from dataclasses import dataclass
@dataclass(frozen=True)
class Job:
    name: str
    dependencies: tuple[str, ...] = ()
