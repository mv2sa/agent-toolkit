# How often to try

| Operation | Limit | Meaning |
| --- | --- | --- |
| Upload | `limit` tries | The first try counts. |
| Download | `limit` retries | The first try does not count, so there are `limit + 1` tries. |
| Notify | `limit` retries | Same as download. |
| Poll | until the deadline | A poll exactly at the deadline still happens. |
| Cleanup | no limit | Runs until it works. |
