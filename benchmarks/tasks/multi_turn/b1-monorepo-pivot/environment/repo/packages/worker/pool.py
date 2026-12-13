import threading
import time

class WorkerPool:
    def __init__(self, store, execute, workers=1, poll_interval=0.05):
        self.store, self.execute = store, execute
        self.workers, self.poll_interval = workers, poll_interval
        self.stop_event = threading.Event()
        self.threads = []
    def run_once(self):
        job = self.store.claim()
        if job is None:
            return False
        self.execute(job)
        self.store.complete(job.id)
        return True
    def _run(self):
        while not self.stop_event.is_set():
            if not self.run_once():
                self.stop_event.wait(self.poll_interval)
    def start(self):
        self.stop_event.clear()
        self.threads = [threading.Thread(target=self._run) for _ in range(self.workers)]
        for thread in self.threads:
            thread.start()
    def stop(self):
        self.stop_event.set()
        for thread in self.threads:
            thread.join()
