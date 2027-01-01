# Reading lists

`get(path, page)` returns `{"items": [...], "next": page or None}`. The first page is `1`. `next` is the value to pass for the following page. Treat it as opaque: it is not always the next number.

- A list is complete only after the page whose `next` is `None`. There is no limit on the number of pages.
- Counts and searches cover every page too.
- If any page fails, `get` raises `TrackerError`. Pass it on. Never return part of a list as if it were all of it.
- A search may stop early once it has its answer.
