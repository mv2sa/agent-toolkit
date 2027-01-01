"""The job queue: a list of {"id", "priority", "paused"}, oldest first."""


def ordered(jobs):
    return sorted(jobs, key=lambda job: job["priority"])


def next_job(jobs):
    """Return the job to run now, or None."""
    return next((job for job in ordered(jobs) if not job["paused"]), None)


def find(jobs, identifier):
    return next((job for job in jobs if job["id"] == identifier), None)
