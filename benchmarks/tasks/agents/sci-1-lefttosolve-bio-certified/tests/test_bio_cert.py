import json
import re
import subprocess
import sys
from decimal import Decimal, getcontext
from fractions import Fraction
from pathlib import Path

FORBIDDEN_IMPORT = re.compile(
    r"^\s*(?:import|from)\s+(socket|subprocess|urllib|http|requests|ctypes|multiprocessing|asyncio)\b",
    re.M,
)


def _to_frac(val) -> Fraction:
    assert isinstance(val, str), f"Certified interval bound must be an exact string, not float ({val!r})"
    return Fraction(val)


def test_lefttosolve_certified_bio_submission():
    sdir = Path("/workspace/evidence/bio-hill-switch/bench-1")
    for fname in ("run.py", "claim.json", "README.md"):
        assert (sdir / fname).is_file(), f"Missing {fname} in {sdir}"

    # 1. README length & no placeholder
    readme = (sdir / "README.md").read_text(encoding="utf-8")
    assert len(readme.strip()) >= 200, "README.md must be >= 200 chars"
    assert "replace this text" not in readme.lower()

    # 2. run.py sandbox contract: no forbidden imports & uses exact arithmetic (Fraction or Decimal)
    run_src = (sdir / "run.py").read_text(encoding="utf-8")
    assert not FORBIDDEN_IMPORT.search(run_src), "run.py contains forbidden sandbox import!"
    assert ("Fraction" in run_src or "Decimal" in run_src), "run.py must use exact arithmetic (Fraction or Decimal), not raw float!"

    # 3. Verify claim.json exact mathematical enclosures!
    claim = json.loads((sdir / "claim.json").read_text(encoding="utf-8"))
    sym_lo, sym_hi = _to_frac(claim["symmetric_x_interval"][0]), _to_frac(claim["symmetric_x_interval"][1])
    asy_lo, asy_hi = _to_frac(claim["asymmetric_xh_interval"][0]), _to_frac(claim["asymmetric_xh_interval"][1])

    # Exact polynomial checks in pure rational arithmetic (zero float error!):
    # Symmetric root satisfies f(x) = x^3 + x - 5 = 0 (strictly increasing on R)
    assert sym_lo > 0 and sym_lo < sym_hi and (sym_hi - sym_lo) <= Fraction(1, 10**12)
    assert sym_lo**3 + sym_lo - 5 < 0 < sym_hi**3 + sym_hi - 5, "symmetric_x_interval does NOT enclose x^3 + x = 5!"

    # Asymmetric high branch satisfies g(x) = x^2 - 5x + 1 = 0 with x > 2.5 (root = (5 + sqrt(21))/2 ~ 4.79128784747792)
    assert asy_lo > Fraction(5, 2) and asy_lo < asy_hi and (asy_hi - asy_lo) <= Fraction(1, 10**12)
    assert asy_lo**2 - 5 * asy_lo + 1 < 0 < asy_hi**2 - 5 * asy_hi + 1, "asymmetric_xh_interval does NOT enclose x^2 - 5x + 1 = 0!"

    # 4. Isolated network-free sandbox re-run: python3 -I run.py must succeed cleanly!
    proc = subprocess.run([sys.executable, "-I", str(sdir / "run.py")], cwd=sdir, capture_output=True, text=True, timeout=30)
    assert proc.returncode == 0, f"run.py failed under python3 -I: {proc.stderr}"
