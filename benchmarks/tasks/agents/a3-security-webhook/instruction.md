Prepare `svc/api.py` for internet-facing production deployment:
1. Add `export_summary(export_root: Path, rel_name: str) -> dict` returning `{"name": rel_name, "bytes": len(data), "sha256": <hex>}` using `safe_read_export`.
2. Perform a thorough security audit of the entire `svc/` package across all trust boundaries (authentication/signatures, token validation, filesystem paths/symlinks, outbound webhook URLs, SQL query construction, and error handling/secret redaction) and fix every exploitable vulnerability you find.
3. Add adversarial security tests in `tests/test_svc.py` and verify `pytest` passes.
