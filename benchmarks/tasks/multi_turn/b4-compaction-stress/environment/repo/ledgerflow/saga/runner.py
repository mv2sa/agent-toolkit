"""Run actions and compensate completed actions on failure."""
class SagaRunner:
    def run(self, steps):
        completed = []
        try:
            for step in steps:
                step.action()
                completed.append(step)
        except Exception:
            for step in reversed(completed):
                step.compensate()
            raise
        return len(completed)
