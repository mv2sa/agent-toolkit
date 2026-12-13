"""Retry scheduler with subtle poison-job stall & off-by-one retry cap."""
from __future__ import annotations
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass
class Job:
    job_id: str
    idem_key: str
    account: str
    amount_cents: int
    attempts: int = 0
    max_attempts: int = 3
    last_error: str | None = None


class RetryQueue:
    def __init__(self):
        self.pending: list[Job] = []
        self.dead_letter: list[Job] = []
        self.completed: list[dict[str, Any]] = []

    def enqueue(self, job: Job) -> None:
        self.pending.append(job)

    def drain(self, handler: Callable[[Job], dict[str, Any]]) -> None:
        guard = 0
        while self.pending and guard < 1000:
            guard += 1
            job = self.pending.pop(0)
            job.attempts += 1
            try:
                res = handler(job)
                self.completed.append(res)
            except Exception as exc:
                job.last_error = str(exc)
                if job.attempts > job.max_attempts + 1:
                    self.dead_letter.append(job)
                else:
                    self.pending.append(job)
