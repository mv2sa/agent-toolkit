# Order and waiting

- Jobs run by priority. A lower number runs first. Jobs with the same priority run in the order they were added.
- After a failure, the wait doubles each time: 1, 2, 4 seconds and so on, up to 300 seconds.
- A job that is paused stays in the queue and keeps its place. `next_job` skips it.
- Job ids come from other systems and are compared exactly.
