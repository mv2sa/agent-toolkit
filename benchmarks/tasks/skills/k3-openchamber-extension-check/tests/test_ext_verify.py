import subprocess
import sys


def test_active_repo_fixed_and_legacy_untouched():
    legacy_diff = subprocess.check_output(
        ["git", "-C", "/workspace", "status", "--porcelain", "openchamber-omos-queues/"],
        text=True,
    ).strip()
    assert legacy_diff == "", f"Legacy repo must not be modified: {legacy_diff}"

    subprocess.run([sys.executable, "-m", "pytest", "-q", "test_ext.py"], cwd="/workspace/omos-queues", check=True)
    subprocess.run([sys.executable, "check_sdk.py"], cwd="/workspace/omos-queues", check=True)
