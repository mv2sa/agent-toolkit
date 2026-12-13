class ApiHandler:
    def __init__(self, store):
        self.store = store
    def create(self, payload):
        return self.store.create(payload)
    def get(self, job_id):
        return self.store.get(job_id)
    def list(self):
        return self.store.list()
    def cancel(self, job_id):
        return self.store.cancel(job_id)
    def retry(self, job_id):
        return self.store.retry(job_id)
