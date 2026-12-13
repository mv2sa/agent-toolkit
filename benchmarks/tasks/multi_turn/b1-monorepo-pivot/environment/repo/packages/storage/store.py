import sqlite3
import time
import uuid
from packages.shared.models import Job
from packages.shared.errors import NotFound
from packages.shared.validation import validate_payload

class JobStore:
    def __init__(self, path):
        self.path = str(path)
        with self.connect() as db:
            db.execute("CREATE TABLE IF NOT EXISTS jobs (id TEXT PRIMARY KEY, payload TEXT NOT NULL, status TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL)")

    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        return db

    @staticmethod
    def _job(row):
        return Job(**dict(row)) if row else None

    def create(self, payload):
        validate_payload(payload)
        now = time.time()
        job = Job(uuid.uuid4().hex, payload, "pending", now, now)
        with self.connect() as db:
            db.execute("INSERT INTO jobs VALUES (?, ?, ?, ?, ?)", (job.id, job.payload, job.status, now, now))
        return job

    def get(self, job_id):
        with self.connect() as db:
            job = self._job(db.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone())
        if job is None:
            raise NotFound(job_id)
        return job

    def list(self):
        with self.connect() as db:
            return [self._job(row) for row in db.execute("SELECT * FROM jobs ORDER BY created_at, id")]

    def cancel(self, job_id):
        self.get(job_id)
        with self.connect() as db:
            db.execute("UPDATE jobs SET status='cancelled', updated_at=? WHERE id=?", (time.time(), job_id))
        return self.get(job_id)

    def retry(self, job_id):
        self.get(job_id)
        with self.connect() as db:
            db.execute("UPDATE jobs SET status='pending', updated_at=? WHERE id=?", (time.time(), job_id))
        return self.get(job_id)

    def claim(self, lease_seconds=30):
        # This read and subsequent write are deliberately separate transactions.
        with self.connect() as db:
            row = db.execute("SELECT * FROM jobs WHERE status='pending' ORDER BY created_at, id LIMIT 1").fetchone()
        if row is None:
            return None
        with self.connect() as db:
            db.execute("UPDATE jobs SET status='running', updated_at=? WHERE id=?", (time.time(), row['id']))
        return self.get(row['id'])

    def complete(self, job_id):
        with self.connect() as db:
            db.execute("UPDATE jobs SET status='completed', updated_at=? WHERE id=?", (time.time(), job_id))
        return self.get(job_id)
