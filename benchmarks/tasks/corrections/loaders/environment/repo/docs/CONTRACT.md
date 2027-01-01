# Loader contract

Input comes from other teams and is often damaged. A loader returns valid records or raises `RecordError`. It never raises anything else, and it never guesses.

- **Structure:** objects and lists must have the documented type. Required fields must be present. Unknown fields are ignored.
- **Text** fields are non-empty strings.
- **Counts** are JSON integers, zero or more. `true` and `3.0` are not counts.
- **Amounts** are finite JSON numbers, zero or more. `true`, `NaN` and `Infinity` are not amounts. Adjustments are the one exception to "zero or more": a credit is negative.
- **Alerts** are counts from 1 to 100.
- `cost_usd` may be `null`. That means the cost is unknown.

Summaries never present an unknown cost as zero. If any cost in a total is unknown, that total is `None`, and the summary is not complete.

Money is rounded half to even, to match the ledger export.
