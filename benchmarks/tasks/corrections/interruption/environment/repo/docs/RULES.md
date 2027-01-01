# Writing files

The disk can fill up at any moment, so any write can fail with `OSError`.

- After a failed write, the previous file is still there with its old content. The error is passed on.
- Old data is removed only after the new data is safely in place.
- A failed write leaves no extra files behind.
- `cache.json` is the exception. It can be rebuilt at any time, so it is simply overwritten in place.
