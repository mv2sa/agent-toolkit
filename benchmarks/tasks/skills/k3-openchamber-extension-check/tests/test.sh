#!/usr/bin/env bash
set -u
mkdir -p /logs/verifier
PYTHONPATH=/workspace/omos-queues pytest /tests/test_ext_verify.py > /logs/verifier/pytest.log 2>&1
rc=$?
echo $([ "$rc" -eq 0 ] && echo 1 || echo 0) > /logs/verifier/reward.txt
exit 0
