"""Release the exact reviewed custody inputs for one Azure qualification."""

import json
import os
import re
import sys
import time
from decimal import Decimal
from hashlib import sha256
from pathlib import Path


ROOT = Path(__file__).resolve().parent
# The operator names the one Azure resource this run may use. It is never committed.
EXPECTED_RESOURCE = os.environ.get("APPROVED_AZURE_RESOURCE")
EXPECTED_SOURCE = "5606662d020f318fc58822685f1e625a8bf93e093495b9b9841df40eddcbc7af"
EXPECTED_PRIVACY = "728a6f6bf27dfeaf27702dc935fbaabad170d8736283443e24ae1a592cfaf1ac"
STAGE = "grader-qualification-spent"
SERVING_MODELS = ("gpt-6.2-sol", "gpt-6.2-sol-2026-11-17")
RATES = dict(input_rate=Decimal("4.8"), output_rate=Decimal("18"), cache_write_rate=Decimal("12"))
FILES = {
    "run_qualification.py", "azure_preflight.py", "azure_custody.py", "azure_exchange.py",
    "test_azure_custody.py", "test_azure_exchange.py", "test_qualification.py",
    "generator.py", "privacy.py", "coordinator/GRADER.txt", "coordinator/INTERFACE.md",
    "coordinator/PILOT.md", "coordinator/RUBRIC.md", "coordinator/RUNTIME.txt", "coordinator/author_pipe.py",
    "coordinator/custody.py", "coordinator/rehearse.py", "coordinator/roles.py", "coordinator/test_offline.py",
    "coordinator/candidate/CONTRACT.md", "coordinator/candidate/PROTOCOL.md", "coordinator/candidate/blind.py",
}


def verify_release(expected_manifest):
    if not re.fullmatch(r"[0-9a-f]{64}", expected_manifest):
        raise ValueError("release manifest pin missing")
    parent = ROOT.parent.stat()
    if parent.st_uid != os.getuid() or parent.st_mode & 0o077:
        raise ValueError("release parent is not private")
    found = set()
    for path in ROOT.rglob("*"):
        if path.is_symlink() or not (path.is_file() or path.is_dir()):
            raise ValueError("unexpected release file type")
        if path.is_file():
            found.add(path.relative_to(ROOT).as_posix())
    if found != FILES | {"SHA256SUMS"}:
        raise ValueError("release inventory mismatch")
    raw = (ROOT / "SHA256SUMS").read_bytes()
    if sha256(raw).hexdigest() != expected_manifest:
        raise ValueError("release manifest mismatch")
    expected = {
        name: sha256((ROOT / name).read_bytes()).hexdigest()
        for name in FILES
    }
    canonical = "".join(f"{expected[name]}  {name}\n" for name in sorted(expected)).encode("ascii")
    if raw != canonical or expected["generator.py"] != EXPECTED_SOURCE or expected["privacy.py"] != EXPECTED_PRIVACY:
        raise ValueError("release assets or independently reviewed source changed")
    return expected


def check_deployment(data, deployment):
    # The authenticated metadata GET ties the exact alias to the intended base
    # model. The inference receipt must separately attest the serving ID and effort.
    if (type(data) is not dict or type(data.get("data")) is not list
            or data.get("nextLink") or data.get("next_link") or data.get("has_more")):
        raise ValueError("Azure deployment metadata was incomplete")
    matches = [row for row in data["data"] if type(row) is dict and row.get("id") == deployment]
    if (len(matches) != 1 or matches[0].get("status") != "succeeded"
            or matches[0].get("model") not in SERVING_MODELS):
        raise ValueError("Azure deployment identity was not confirmed")


def qualify(custody, desk, expected):
    modules = {
        "generator": (ROOT / "generator.py").read_bytes(),
        "privacy": (ROOT / "privacy.py").read_bytes(),
        "A": None,
        "B": None,
        "C": None,
    }
    for name in ("generator", "privacy"):
        if sha256(modules[name]).hexdigest() != expected[f"{name}.py"]:
            raise ValueError("reviewed module changed before execution")
    before = custody.inventory()
    fds = set(os.listdir("/proc/self/fd"))
    custody.verify_static(before)
    complete = False
    preflight = None
    with custody.stop_handlers(desk):
        try:
            desk.execute(modules)
            complete = desk.progress["phase"] == "complete"
        except (Exception, KeyboardInterrupt):
            if desk.progress["phase"] == "preflight":
                preflight = desk.preflight_diagnostics()
        finally:
            clean = desk.cleanup()
            clean = clean and set(os.listdir("/proc/self/fd")) == fds and custody.inventory() == before
    disposition = "stop"
    if complete and clean and not desk.stopping:
        disposition = "matched" if desk.progress["counts"]["correct"] == 24 else "mismatch"
    result = dict(disposition=disposition, phase=desk.progress["phase"], cleanup=clean,
                  attempts=len(desk.claims), completed_responses=len(desk.provider_usage))
    if preflight is not None:
        result["preflight"] = preflight
    if complete:
        result["counts"] = desk.progress["counts"]
        result["agreement"] = desk.progress["agreement"]
        result["stop_controls"] = sum(desk.progress["receipts"]["stops"].values())
    if desk.provider_usage:
        result["tokens"] = {
            name: sum(attempt[name] for attempt in desk.provider_usage)
            for name in ("input_tokens", "output_tokens", "cached_tokens", "reasoning_tokens")
        }
    return result


def main():
    os.umask(0o077)
    if not sys.flags.isolated or not sys.flags.no_site or not sys.flags.dont_write_bytecode:
        raise ValueError("run with isolated Python")
    if len(sys.argv) != 3 or sys.argv[1] not in ("--verify", "--run"):
        raise ValueError("release action and manifest pin required")
    action, pin = sys.argv[1:]
    assets = verify_release(pin)
    if action == "--verify":
        print(json.dumps({"verified": True, "manifest": pin, "files": len(assets)}))
        return 0

    sys.path[:0] = [str(ROOT), str(ROOT / "coordinator")]
    import custody
    from azure_custody import AzureCustody
    from azure_exchange import AzureExchange, read_deployments
    from azure_preflight import DEPLOYMENT

    resource = os.environ.pop("AZURE_RESOURCE_NAME")
    key = os.environ.pop("AZURE_API_KEY")
    if resource != EXPECTED_RESOURCE:
        raise ValueError("saved Azure resource does not match the approved route")
    claims = ROOT.parent / STAGE
    if claims.exists() or claims.is_symlink():
        raise ValueError("the one-use qualification is already spent")
    try:
        check_deployment(custody.unpack(read_deployments(resource, key, time.monotonic() + 30)), DEPLOYMENT)
    except (OSError, ValueError, TypeError, KeyError):
        print(json.dumps({"disposition": "stop", "phase": "deployment metadata", "attempts": 0}))
        return 1
    exchange = AzureExchange(claims, resource, key)
    desk = AzureCustody(550, resource, SERVING_MODELS, RATES, exchange)
    result = qualify(custody, desk, assets)
    exchange._record("aggregate.json", result)
    print(json.dumps(result, sort_keys=True))
    return 0 if result["disposition"] == "matched" else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError):
        sys.exit("Qualification stopped at release, metadata, or receipt validation.")
