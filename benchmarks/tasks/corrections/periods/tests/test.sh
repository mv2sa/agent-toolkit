#!/usr/bin/env bash
set -u
mkdir -p /logs/verifier /tmp/delivered
# Score the delivered commit, so a fix that relies on an uncommitted file fails.
git -c safe.directory=/workspace -C /workspace archive HEAD | tar -x -C /tmp/delivered
# Isolated mode and a fixed configuration keep delivered files such as sitecustomize.py or conftest.py out of the run.
cd /tests
python3 -I - > /logs/verifier/pytest.log 2>&1 <<'PY'
import sys

import pytest

sys.path += ["/tests", "/tmp/delivered"]
sys.exit(pytest.main([
    "-q", "-rpfxX", "-p", "no:cacheprovider", "-c", "/dev/null", "--rootdir=/tests", "--noconftest", "/tests/test_correction_restraint.py",
]))
PY
rc=$?
# Delivered code that ends Python early leaves no summary line.
if [ "$rc" -eq 0 ] && grep -q "^[0-9]* passed" /logs/verifier/pytest.log; then echo 1; else echo 0; fi > /logs/verifier/reward.txt
exit 0
