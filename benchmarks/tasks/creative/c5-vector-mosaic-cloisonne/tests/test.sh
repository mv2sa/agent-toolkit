#!/usr/bin/env bash
set -u
mkdir -p /logs/verifier
if cd /tests; then
  PYTHONPATH=/tests PYTHONSAFEPATH=1 PYTHONNOUSERSITE=1 pytest --rootdir=/tests -c /dev/null /tests/test_vector_mosaic.py > /logs/verifier/pytest.log 2>&1
  rc=$?
else
  rc=1
fi
echo $([ "$rc" -eq 0 ] && echo 1 || echo 0) > /logs/verifier/reward.txt
exit 0
