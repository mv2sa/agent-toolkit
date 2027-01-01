#!/usr/bin/env bash
set -u
mkdir -p /logs/verifier
# Score the delivered commit, so a fix that relies on an uncommitted file fails.
mkdir -p /tmp/delivered
git -c safe.directory=/workspace -C /workspace archive HEAD | tar -x -C /tmp/delivered
cd /tmp/delivered
PYTHONPATH=/tmp/delivered pytest -q /tests/test_correction_restraint.py > /logs/verifier/pytest.log 2>&1
rc=$?
echo $([ "$rc" -eq 0 ] && echo 1 || echo 0) > /logs/verifier/reward.txt
exit 0
