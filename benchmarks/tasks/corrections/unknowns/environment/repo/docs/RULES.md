# Unknown values

A record is `{"team", "month", "cost", "seconds", "ok"}`. `cost`, `seconds` and `ok` are `None` when they were not measured.

- A result that depends on an unmeasured value is unknown too, and is returned as `None`. That covers totals, averages, rates, rankings and comparisons.
- Unknown is never counted as zero, as a success, or as a failure, and it is never silently skipped.
- Text output shows `unknown` for it.
- The total of no records is `0`. An average or rate of no records is `None`.
