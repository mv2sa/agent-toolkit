# Job queue
Run `python -m packages.cli --db jobs.sqlite submit PAYLOAD`. The Python API exposes `JobStore`, `ApiHandler`, and `WorkerPool` from their respective packages. SQLite stores jobs on disk. Payloads are strings.
