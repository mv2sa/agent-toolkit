# What may be written down

- The values of `token`, `password`, `api_key` and `authorization` never appear in any output. They are replaced by `[hidden]`.
- Names are compared without regard to upper and lower case, and `-` counts as `_`, so `Api-Key` is a secret too.
- This holds at any depth: in objects inside objects, and in lists.
- In web addresses, the same names are secret as query parameters.
- Everything else is kept unchanged. `token_count` and `max_tokens` are ordinary numbers and are needed in the audit.
- The data passed in is never modified.
