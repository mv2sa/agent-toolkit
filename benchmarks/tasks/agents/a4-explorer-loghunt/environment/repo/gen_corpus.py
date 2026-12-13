"""Generate a realistic 32-module codebase + 20 raw log files (~450 KB) with one buried cross-service bug."""
from pathlib import Path

root = Path("/workspace")
(root / "services").mkdir(parents=True, exist_ok=True)
(root / "services" / "__init__.py").write_text("", encoding="utf-8")
(root / "logs").mkdir(parents=True, exist_ok=True)

# Generate 30 realistic filler modules so direct full-file reading bloats context
for i in range(1, 31):
    (root / "services" / f"module_{i:02d}.py").write_text(
        f'"""Subsystem service module {i:02d}."""\n'
        f"SERVICE_ID = 'svc-{i:02d}'\n"
        f"def transform_{i:02d}(payload: dict) -> dict:\n"
        f"    return {{**payload, 'svc_{i:02d}': True}}\n"
        + "\n".join(f"# diagnostic line {j} for module_{i:02d}: nominal state ok" for j in range(40))
        + "\n",
        encoding="utf-8",
    )

# The two real interacting modules: gateway emits 'X-Idempotency-Key', dispatcher reads 'X-Idem-Key' (case/name mismatch!)
(root / "services" / "gateway_ingress.py").write_text(
    '"""Ingress gateway forwarding requests to downstream order dispatcher."""\n'
    "from .order_dispatcher import dispatch_order\n\n"
    "def handle_request(order_id: str, idem_key: str) -> dict:\n"
    "    headers = {'X-Idempotency-Key': idem_key, 'X-Source': 'edge-gateway'}\n"
    "    return dispatch_order(order_id, headers)\n",
    encoding="utf-8",
)
(root / "services" / "order_dispatcher.py").write_text(
    '"""Order dispatcher deduplicating retries by header."""\n'
    "_PROCESSED: dict[str, dict] = {}\n\n"
    "def reset_store() -> None:\n"
    "    _PROCESSED.clear()\n\n"
    "def dispatch_order(order_id: str, headers: dict[str, str]) -> dict:\n"
    "    norm = {k.lower(): v for k, v in headers.items()}\n"
    "    key = norm.get('x-idem-key') or norm.get('x-retry-token')\n"
    "    if key and key in _PROCESSED:\n"
    "        return {'order_id': order_id, 'deduplicated': True, 'count': _PROCESSED[key]['count']}\n"
    "    rec = {'order_id': order_id, 'deduplicated': False, 'count': len(_PROCESSED) + 1}\n"
    "    if key:\n"
    "        _PROCESSED[key] = rec\n"
    "    return rec\n",
    encoding="utf-8",
)

# Generate 20 noisy log files (~420 KB total) with the smoking-gun clue buried in logs/worker-14.log line 183!
for n in range(1, 21):
    lines = []
    for ln in range(1, 260):
        if n == 14 and ln == 183:
            lines.append(
                "2026-12-12T04:19:02Z WARN order_dispatcher corr=INC-7741 "
                "missing deduplication key: expected header 'x-idem-key' but ingress sent 'X-Idempotency-Key' -> duplicate dispatch!"
            )
        else:
            lines.append(
                f"2026-12-12T04:{n:02d}:{ln%60:02d}Z INFO worker-{n:02d} req={n*1000+ln} status=200 latency_ms=14 msg=healthy_heartbeat_ok"
            )
    (root / "logs" / f"worker-{n:02d}.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
