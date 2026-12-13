#!/bin/sh
mkdir -p /logs/verifier
export PYTHONDONTWRITEBYTECODE=1
export PYTEST_ADDOPTS="-p no:cacheprovider"
PYTHONPATH=/workspace pytest /tests/test_*.py > /logs/verifier/pytest.log 2>&1
rc=$?
if [ "$rc" -eq 0 ]; then echo 1 > /logs/verifier/reward.txt; else echo 0 > /logs/verifier/reward.txt; fi
exit 0
