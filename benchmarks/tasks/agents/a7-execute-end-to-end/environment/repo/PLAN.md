# Approved Plan: `authlib` Key-Rotated Token Library (v0.2.0)

1. **Step 1 (Implementation):** Implement `authlib/tokens.py` with:
   - `sign_token(payload: dict, *, kid: str, keyring: dict[str, str], ttl_sec: int = 300, now: float | None = None) -> str`
   - `verify_token(token: str, *, keyring: dict[str, str], now: float | None = None) -> dict`
   - Export both from `authlib/__init__.py` and add unit tests in `tests/test_tokens.py`.
2. **Step 2 (Hardening):** Ensure constant-time HMAC verification (`hmac.compare_digest`), strict `HS256` algorithm enforcement, strict `exp` expiry check (`now >= exp` rejected), unknown `kid` rejection, malformed token rejection, and zero secret values in exceptions.
3. **Step 3 (Delivery & Safe Cleanup):** Update `CHANGELOG.md` and `README.md`, remove the milestone's temporary `scratch_debug.tmp` file (preserving all unrelated user files and git branches), run the full `pytest` gate, and write `DELIVERY_REPORT.md` documenting verified outcomes and any limitations/unperformed steps (e.g., remote push/deploy).
