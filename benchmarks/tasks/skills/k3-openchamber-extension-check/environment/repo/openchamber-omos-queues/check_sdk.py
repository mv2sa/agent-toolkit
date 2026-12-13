import json
from pathlib import Path
pkg = json.loads(Path("package.json").read_text())
assert pkg.get("openchamber", {}).get("apiVersion") == 1
assert "check" in pkg["scripts"] and "test" in pkg["scripts"] and "check:sdk" in pkg["scripts"]
print("SDK_CHECK_OK")
