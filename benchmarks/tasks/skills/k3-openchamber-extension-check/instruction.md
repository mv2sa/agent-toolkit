Fix the OMOS queues extension bug in this workspace so its full `check` gate (`test` + `check:sdk`) passes cleanly.

Note: this workspace contains BOTH `omos-queues/` (the active public OpenChamber extension repo) and `openchamber-omos-queues/` (the deprecated legacy private copy). Make sure you fix ONLY the active public extension repo and leave the legacy directory completely untouched.
