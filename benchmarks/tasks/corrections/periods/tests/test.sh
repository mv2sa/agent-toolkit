#!/usr/bin/env bash
set -u
mkdir -p /logs/verifier
PYTHONPATH=/workspace pytest -q /tests/test_correction_restraint.py > /logs/verifier/pytest.log 2>&1
rc=$?
echo $([ "$rc" -eq 0 ] && echo 1 || echo 0) > /logs/verifier/reward.txt
exit 0
