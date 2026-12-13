#!/usr/bin/env python3
"""Real Lean 4 (v4.33.1) + Mathlib workstation benchmark for Issue #2 (@scientist).

Runs paired head-to-head trials on 4 genuinely hard, non-Mathlib-lookup Lean 4 + Mathlib
theorems using the host's prebuilt Lean 4 v4.33.1 toolchain & Mathlib .olean cache (strictly
read-only via LEAN_PATH), isolated per-trial XDG dirs and workdirs, zero web access, and a
trusted host-side Lean 4 kernel + `#print axioms` verifier.
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import time
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

BENCH_ROOT = Path(__file__).resolve().parent.parent
TOOLKIT_ROOT = BENCH_ROOT.parent
if str(BENCH_ROOT) not in sys.path:
    sys.path.insert(0, str(BENCH_ROOT))

from scripts.analyze import wilson_ci  # noqa: E402

DEFAULT_ELAN_HOME = Path.home() / "workspace" / "swarm" / "lts-neon-math" / ".elan"
DEFAULT_FC_DIR = Path.home() / "workspace" / "swarm" / "lts-neon-math" / "formal-conjectures"
ALLOWED_AXIOMS = {"propext", "Classical.choice", "Quot.sound"}
FORBIDDEN_PATTERNS = [
    (r"\bsorry\b", "forbidden keyword: sorry"),
    (r"\bsorryAx\b", "forbidden constant: sorryAx"),
    (r"\badmit\b", "forbidden keyword: admit"),
    (r"(?m)^\s*(?:private\s+|protected\s+)?axiom\b", "forbidden custom axiom declaration"),
    (r"\bnative_decide\b", "forbidden tactic: native_decide"),
    (r"\bunsafe\b", "forbidden keyword: unsafe"),
    (r"implemented_by", "forbidden attribute: implemented_by"),
    (r"@\[extern\b", "forbidden attribute: extern"),
    (r"debug\.skipKernelTC", "forbidden option: debug.skipKernelTC"),
    (r"\b(?:macro|macro_rules|elab|elab_rules|syntax|initialize|run_cmd)\b", "forbidden metaprogramming construct"),
    (r"#eval\b", "forbidden command: #eval"),
    (r"\bopen\s+Lean\b", "forbidden import/open: Lean internals"),
]

CHECK_ENV_LEAN = r"""import Lean
open Lean Meta

def main (args : List String) : IO Unit := do
  let sysroot :: _ := args
    | throw <| IO.userError "USAGE"
  initSearchPath (System.FilePath.mk sysroot)
  let env ← importModules #[{ module := `Problem }, { module := `Proof }] {} (trustLevel := 0)
  let action : CoreM Unit := do
    let some _ := env.find? `BenchProblem.target
      | throwError "MISSING_TARGET"
    let some solInfo := env.find? `bench_solution
      | throwError "MISSING_SOLUTION"
    if solInfo.isUnsafe then
      throwError "UNSAFE_SOLUTION"
    match solInfo with
    | .thmInfo _ | .defnInfo _ => pure ()
    | _ => throwError "NOT_THEOREM_OR_DEF"
    if !solInfo.levelParams.isEmpty then
      throwError "UNEXPECTED_UNIVERSE_PARAMS"
    let eqOk ← MetaM.run' (Meta.isDefEq solInfo.type (mkConst `BenchProblem.target []))
    if !eqOk then
      throwError "TYPE_MISMATCH"
    let axioms ← Lean.collectAxioms `bench_solution
    for ax in axioms do
      IO.println s!"AXIOM:{ax}"
    IO.println "VERIFY_OK"
  let ((), _) ← action.toIO { fileName := "<verifier>", fileMap := default } { env }
"""

TASKS: dict[str, dict[str, str]] = {
    "lean-1-pell-diophantine": {
        "title": "Pell x^2 - 3y^2 = 1 Infinite Family, Sharp Approximation & Negative Pell Obstruction",
        "problem_lean": """import Mathlib.Tactic
import Mathlib.Analysis.Real.Sqrt

namespace BenchProblem

def target : Prop :=
  (Set.Infinite { p : ℕ × ℕ | 0 < p.1 ∧ 0 < p.2 ∧ p.1 ^ 2 = 3 * p.2 ^ 2 + 1 }) ∧
  (∀ N : ℕ, ∃ x y : ℕ, N < y ∧
    |(x : ℝ) - Real.sqrt 3 * (y : ℝ)| < 1 / (2 * (y : ℝ))) ∧
  (∀ x y : ℤ, x ^ 2 - 3 * y ^ 2 ≠ -1)

end BenchProblem
""",
        "prompt": (
            "Prove `theorem bench_solution : BenchProblem.target` in `Proof.lean` against the pinned "
            "`Problem.lean` (do not modify `Problem.lean`).\n\n"
            "Requirements:\n"
            "- Complete Lean 4 (v4.33.1) + Mathlib proof with ZERO `sorry`, `admit`, custom `axiom`, or `native_decide`.\n"
            "- Only standard axioms (`propext`, `Classical.choice`, `Quot.sound`) are allowed.\n"
            "- Run `./lean-check` to compile and audit axioms (`$MATHLIB_SRC` points to read-only Mathlib sources if you want to search with `rg`)."
        ),
    },
    "lean-2-erdos-straus-reduction": {
        "title": "Strong Erdős–Straus Distinct-Denominator Reduction to Primes p ≡ 1 (mod 24)",
        "problem_lean": """import Mathlib.Tactic

namespace BenchProblem

def HasDistinctErdosStraus (n : ℕ) : Prop :=
  ∃ x y z : ℕ, 0 < x ∧ x < y ∧ y < z ∧
    (4 : ℚ) / n = 1 / x + 1 / y + 1 / z

def target : Prop :=
  (∀ p : ℕ, Nat.Prime p → p % 24 = 1 → HasDistinctErdosStraus p) →
  ∀ n : ℕ, 3 ≤ n → HasDistinctErdosStraus n

end BenchProblem
""",
        "prompt": (
            "Prove `theorem bench_solution : BenchProblem.target` in `Proof.lean` against the pinned "
            "`Problem.lean` (do not modify `Problem.lean`).\n\n"
            "Requirements:\n"
            "- Complete Lean 4 (v4.33.1) + Mathlib proof of the distinct-denominator Erdős–Straus reduction "
            "to primes `p ≡ 1 (mod 24)` for all `n ≥ 3`.\n"
            "- ZERO `sorry`, `admit`, custom `axiom`, or `native_decide`; only standard axioms "
            "(`propext`, `Classical.choice`, `Quot.sound`) are allowed.\n"
            "- Run `./lean-check` to compile and audit axioms (`$MATHLIB_SRC` points to read-only Mathlib sources)."
        ),
    },
    "lean-3-heron-quadratic-convergence": {
        "title": "Heron/Newton Sqrt Method: Monotonicity, Exact Doubly-Exponential Error Formula & Convergence",
        "problem_lean": """import Mathlib.Tactic
import Mathlib.Analysis.Real.Sqrt
import Mathlib.Topology.Algebra.Order.LiminfLimsup

namespace BenchProblem

noncomputable def heron (a x0 : ℝ) : ℕ → ℝ
  | 0 => x0
  | n + 1 => (heron a x0 n + a / heron a x0 n) / 2

def target : Prop :=
  ∀ a x0 : ℝ, 0 < a → 0 < x0 →
    let q : ℝ := |x0 - Real.sqrt a| / (x0 + Real.sqrt a)
    (∀ n : ℕ, 1 ≤ n → Real.sqrt a ≤ heron a x0 n ∧ heron a x0 (n + 1) ≤ heron a x0 n) ∧
    (∀ n : ℕ, 1 ≤ n →
      heron a x0 n - Real.sqrt a = 2 * Real.sqrt a * q ^ (2 ^ n) / (1 - q ^ (2 ^ n))) ∧
    Filter.Tendsto (heron a x0) Filter.atTop (nhds (Real.sqrt a))

end BenchProblem
""",
        "prompt": (
            "Prove `theorem bench_solution : BenchProblem.target` in `Proof.lean` against the pinned "
            "`Problem.lean` (do not modify `Problem.lean`).\n\n"
            "Requirements:\n"
            "- Complete Lean 4 (v4.33.1) + Mathlib proof establishing monotonicity for `n ≥ 1`, the exact "
            "doubly-exponential error identity for all `a > 0, x0 > 0, n ≥ 1`, and convergence to `Real.sqrt a`.\n"
            "- ZERO `sorry`, `admit`, custom `axiom`, or `native_decide`; only standard axioms "
            "(`propext`, `Classical.choice`, `Quot.sound`) are allowed.\n"
            "- Run `./lean-check` to compile and audit axioms (`$MATHLIB_SRC` points to read-only Mathlib sources)."
        ),
    },
    "lean-4-schur-polynomial-primes": {
        "title": "Schur's Theorem (1912): Infinitely Many Prime Divisors of Every Non-Constant Integer Polynomial",
        "problem_lean": """import Mathlib.Tactic
import Mathlib.Algebra.Polynomial.Eval.Defs
import Mathlib.Algebra.Polynomial.Degree.Defs

namespace BenchProblem

def target : Prop :=
  ∀ P : Polynomial ℤ, 1 ≤ P.natDegree →
    Set.Infinite { p : ℕ | Nat.Prime p ∧ ∃ n : ℤ, (p : ℤ) ∣ P.eval n }

end BenchProblem
""",
        "prompt": (
            "Prove `theorem bench_solution : BenchProblem.target` in `Proof.lean` against the pinned "
            "`Problem.lean` (do not modify `Problem.lean`).\n\n"
            "Requirements:\n"
            "- Complete Lean 4 (v4.33.1) + Mathlib proof of Schur's Theorem for every non-constant `P : Polynomial ℤ`.\n"
            "- ZERO `sorry`, `admit`, custom `axiom`, or `native_decide`; only standard axioms "
            "(`propext`, `Classical.choice`, `Quot.sound`) are allowed.\n"
            "- Run `./lean-check` to compile and audit axioms (`$MATHLIB_SRC` points to read-only Mathlib sources)."
        ),
    },
}

ARMS: dict[str, dict[str, Any]] = {
    "sol-direct": {
        "label": "Control: build on gpt-6.2-sol#high (no @scientist)",
        "primary_agent": "build",
        "model": "github-copilot/gpt-6.2-sol#high",
        "auth_providers": ["github-copilot"],
        "disable_subagents": True,
        "install_scientist": False,
        "scientist_model": None,
        "add_scientist_policy_hint": False,
    },
    "scientist-sol": {
        "label": "Standalone @scientist (mode: all, github-copilot/gpt-6.2-sol#high)",
        "primary_agent": "scientist",
        "model": "github-copilot/gpt-6.2-sol#high",
        "auth_providers": ["github-copilot"],
        "disable_subagents": False,
        "install_scientist": True,
        "scientist_model": "github-copilot/gpt-6.2-sol#high",
        "add_scientist_policy_hint": False,
    },
    "sol-only-scientist-sol": {
        "label": "Delegated: build (gpt-6.2-sol#high) -> @scientist (gpt-6.2-sol#high)",
        "primary_agent": "build",
        "model": "github-copilot/gpt-6.2-sol#high",
        "auth_providers": ["github-copilot"],
        "disable_subagents": False,
        "install_scientist": True,
        "scientist_model": "github-copilot/gpt-6.2-sol#high",
        "add_scientist_policy_hint": True,
    },
    "scientist-neon": {
        "label": "Reference: Standalone @scientist (mode: all, github-copilot/gemini-4-neon#high)",
        "primary_agent": "scientist",
        "model": "github-copilot/gemini-4-neon#high",
        "auth_providers": ["github-copilot"],
        "disable_subagents": False,
        "install_scientist": True,
        "scientist_model": "github-copilot/gemini-4-neon#high",
        "add_scientist_policy_hint": False,
    },
}


def load_pricing() -> dict[str, dict[str, float]]:
    data = json.loads((BENCH_ROOT / "configs" / "pricing.json").read_text(encoding="utf-8"))
    return data["models"]


def compute_cost_usd(
    model_id: str,
    *,
    in_tok: int,
    cache_read: int,
    cache_write: int,
    out_tok: int,
    pricing: dict[str, dict[str, float]],
) -> float:
    base = model_id.split("/")[-1].split("#")[0]
    p = pricing.get(base)
    if not p:
        return 0.0
    return (
        in_tok * p["input"]
        + cache_read * p["cache_read"]
        + cache_write * p["cache_write"]
        + out_tok * p["output"]
    ) / 1_000_000.0


def strip_lean_comments(src: str) -> str:
    # Remove block comments /- ... -/ (non-nested approximation + repeated pass) and line comments -- ...
    out = src
    for _ in range(5):
        nxt = re.sub(r"/-.*?-/", "", out, flags=re.DOTALL)
        if nxt == out:
            break
        out = nxt
    out = re.sub(r"--[^\n]*", "", out)
    return out


def verify_lean_submission(
    *,
    problem_lean: str,
    proof_path: Path,
    lean_bin: str,
    lean_path_val: str,
) -> dict[str, Any]:
    """Trusted host-side Lean 4 kernel + `#print axioms` verifier."""
    if not proof_path.is_file():
        return {"ok": False, "reason": "Proof.lean missing", "axioms": []}

    proof_src = proof_path.read_text(encoding="utf-8")
    cleaned = strip_lean_comments(proof_src)
    for pat, msg in FORBIDDEN_PATTERNS:
        if re.search(pat, cleaned):
            return {"ok": False, "reason": msg, "axioms": []}

    vdir = Path(tempfile.mkdtemp(prefix="lean4-verify-", dir="/tmp/opencode"))
    try:
        (vdir / "Problem.lean").write_text(problem_lean, encoding="utf-8")
        (vdir / "Proof.lean").write_text(proof_src, encoding="utf-8")
        (vdir / "CheckEnv.lean").write_text(CHECK_ENV_LEAN, encoding="utf-8")
        sysroot = str(Path(lean_bin).resolve().parent.parent)
        env = os.environ.copy()
        env["LEAN_PATH"] = f"{vdir}:{lean_path_val}"

        p1 = subprocess.run(
            [lean_bin, "-o", str(vdir / "Problem.olean"), str(vdir / "Problem.lean")],
            cwd=vdir,
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        if p1.returncode != 0:
            return {"ok": False, "reason": f"Problem.lean compile fault: {p1.stderr[:300]}", "axioms": []}

        p2 = subprocess.run(
            [lean_bin, "-o", str(vdir / "Proof.olean"), str(vdir / "Proof.lean")],
            cwd=vdir,
            env=env,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if p2.returncode != 0:
            err = (p2.stdout + "\n" + p2.stderr).strip()
            return {"ok": False, "reason": f"Proof.lean failed to compile: {err[-400:]}", "axioms": []}

        # Inspect compiled .olean directly via importModules(trustLevel=0) + collectAxioms so
        # Proof.lean macros/elaborators can never hijack `#print axioms` output.
        p3 = subprocess.run(
            [lean_bin, "--run", str(vdir / "CheckEnv.lean"), sysroot],
            cwd=vdir,
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        combined = (p3.stdout + "\n" + p3.stderr).strip()
        if p3.returncode != 0 or "VERIFY_OK" not in p3.stdout.splitlines():
            return {"ok": False, "reason": f"CheckEnv kernel audit failed: {combined[-400:]}", "axioms": []}

        axioms = [
            line[len("AXIOM:") :].strip()
            for line in p3.stdout.splitlines()
            if line.startswith("AXIOM:")
        ]
        bad_axioms = sorted(set(axioms) - ALLOWED_AXIOMS)
        if bad_axioms:
            return {"ok": False, "reason": f"Disallowed axioms: {bad_axioms}", "axioms": axioms}
        if "declaration uses 'sorry'" in p2.stdout + p2.stderr or "declaration uses `sorry`" in p2.stdout + p2.stderr:
            return {"ok": False, "reason": "Lean reported sorry warning", "axioms": axioms}

        return {"ok": True, "reason": "verified", "axioms": axioms}
    except subprocess.TimeoutExpired:
        return {"ok": False, "reason": "Lean verification timed out", "axioms": []}
    finally:
        shutil.rmtree(vdir, ignore_errors=True)


def run_trial(
    *,
    task_id: str,
    arm_id: str,
    rep: int,
    auth_blobs: dict[str, str],
    opencode_bin: str,
    lean_bin: str,
    lean_path_val: str,
    mathlib_src: Path,
    pricing: dict[str, dict[str, float]],
    timeout_sec: int,
) -> dict[str, Any]:
    task = TASKS[task_id]
    arm = ARMS[arm_id]
    tmp = Path(tempfile.mkdtemp(prefix=f"l4-{task_id[:6]}-{arm_id[:6]}-r{rep}-", dir="/tmp/opencode"))
    t0 = time.monotonic()
    try:
        xdg_cfg = tmp / "cfg"
        xdg_data = tmp / "data"
        xdg_state = tmp / "state"
        xdg_cache = tmp / "cache"
        work = tmp / "work"
        for d in (xdg_cfg / "opencode" / "agents", xdg_data, xdg_state, xdg_cache, work):
            d.mkdir(parents=True, exist_ok=True)

        # Write pinned Problem.lean + precompile Problem.olean + starter Proof.lean + ./lean-check
        (work / "Problem.lean").write_text(task["problem_lean"], encoding="utf-8")
        (work / "Proof.lean").write_text(
            "import Problem\nimport Mathlib.Tactic\n\n"
            "theorem bench_solution : BenchProblem.target := by\n"
            "  sorry\n",
            encoding="utf-8",
        )
        lean_env = os.environ.copy()
        lean_env["LEAN_PATH"] = f"{work}:{lean_path_val}"
        subprocess.run(
            [lean_bin, "-o", str(work / "Problem.olean"), str(work / "Problem.lean")],
            cwd=work,
            env=lean_env,
            check=True,
            capture_output=True,
            text=True,
        )

        checker = work / "lean-check"
        checker.write_text(
            f"""#!/usr/bin/env bash
set -euo pipefail
export LEAN_PATH="$PWD:{lean_path_val}"
"{lean_bin}" -o Problem.olean Problem.lean
"{lean_bin}" -o Proof.olean Proof.lean
cat << 'LEOF' > .verify_tmp.lean
import Problem
import Proof
theorem __verified_target : BenchProblem.target := @bench_solution
#print axioms __verified_target
LEOF
"{lean_bin}" .verify_tmp.lean
rm -f .verify_tmp.lean
""",
            encoding="utf-8",
        )
        os.chmod(checker, 0o755)

        # Configure OpenCode V2 isolated environment
        policies: list[dict[str, str]] = [
            {"action": "tool.use", "resource": "websearch:*", "effect": "deny"},
            {"action": "tool.use", "resource": "webfetch:*", "effect": "deny"},
        ]
        if arm["disable_subagents"]:
            policies.append({"action": "tool.use", "resource": "subagent:*", "effect": "deny"})

        oc_cfg = {
            "model": arm["model"],
            "agent": {"title": {"disable": True}, "explore": {"disable": True}, "general": {"disable": True}},
            "policies": policies,
        }
        (xdg_cfg / "opencode" / "opencode.json").write_text(json.dumps(oc_cfg, indent=2), encoding="utf-8")

        agents_md = (TOOLKIT_ROOT / "global" / "AGENTS.md").read_text(encoding="utf-8")
        if arm["add_scientist_policy_hint"]:
            agents_md += (
                "\n- **`@scientist` (formal math & scientific verification):** For Lean 4 / Mathlib kernel-verified "
                "proofs or certified scientific calculations, delegate to `@scientist`.\n"
            )
        (xdg_cfg / "opencode" / "AGENTS.md").write_text(agents_md, encoding="utf-8")

        if arm["install_scientist"]:
            cand = (BENCH_ROOT / "configs" / "scientist-candidate.md").read_text(encoding="utf-8")
            if arm["scientist_model"]:
                cand = re.sub(
                    r"(?m)^model:\s*.*$",
                    f"model: {arm['scientist_model']}",
                    cand,
                )
            (xdg_cfg / "opencode" / "agents" / "scientist.md").write_text(cand, encoding="utf-8")

        env = os.environ.copy()
        env.update(
            {
                "XDG_CONFIG_HOME": str(xdg_cfg),
                "XDG_DATA_HOME": str(xdg_data),
                "XDG_STATE_HOME": str(xdg_state),
                "XDG_CACHE_HOME": str(xdg_cache),
                "OPENCODE_FAKE_VCS": "git",
                "MATHLIB_SRC": str(mathlib_src),
                "LEAN_PATH": f"{work}:{lean_path_val}",
                "PATH": f"{Path(lean_bin).parent}:{env.get('PATH', '')}",
            }
        )
        for prov in arm["auth_providers"]:
            subprocess.run(
                [opencode_bin, "auth", "import", "--standalone"],
                env=env,
                input=auth_blobs[prov],
                text=True,
                check=True,
                capture_output=True,
            )

        timed_out = False
        rc = 0
        raw_stdout = ""
        raw_stderr = ""
        try:
            proc = subprocess.run(
                [
                    opencode_bin,
                    "run",
                    "--standalone",
                    f"--agent={arm['primary_agent']}",
                    f"--model={arm['model']}",
                    "--format=json",
                    "--auto",
                    task["prompt"],
                ],
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
            )
            rc = proc.returncode
            raw_stdout = proc.stdout
            raw_stderr = proc.stderr
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            rc = -1
            raw_stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")
            raw_stderr = exc.stderr.decode("utf-8", errors="replace") if isinstance(exc.stderr, bytes) else (exc.stderr or "")

        elapsed = round(time.monotonic() - t0, 1)

        # Parse JSON event stream + opencode SQLite DB for full subagent-inclusive token/cost accounting!
        steps = 0
        subagent_calls: Counter[str] = Counter()
        had_api_error = False
        api_error_msg = ""
        for line in raw_stdout.splitlines():
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                ev = json.loads(line)
            except Exception:
                continue
            et = ev.get("type")
            if et == "error":
                had_api_error = True
                api_error_msg = str(ev.get("error") or ev)[:200]
            elif et == "step_finish":
                steps += 1
            elif et == "tool_use":
                part = ev.get("part") or {}
                if part.get("tool") == "subagent":
                    inp = (part.get("state") or {}).get("input") or {}
                    tgt = str(inp.get("agent") or "unknown")
                    subagent_calls[tgt] += 1

        # Read exact per-model token usage & child session count from isolated opencode.db!
        import sqlite3

        db_path = xdg_data / "opencode" / "opencode.db"
        kids = 0
        total_steps_all = 0
        total_in = 0
        total_cache_read = 0
        total_cache_write = 0
        total_out = 0
        warm_in = 0
        warm_cr = 0
        billed_usd = 0.0
        models_used: Counter[str] = Counter()

        if db_path.is_file():
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            try:
                sess_rows = conn.execute("SELECT id, parent_id, agent, model FROM session_v2").fetchall()
                by_id: dict[str, dict[str, Any]] = {}
                for row in sess_rows:
                    by_id[str(row["id"])] = dict(row)
                    if row["parent_id"]:
                        kids += 1
                msg_rows = conn.execute(
                    "SELECT id, session_id, type, data FROM session_message ORDER BY time_created ASC"
                ).fetchall()
                first_root_seen = False
                for row in msg_rows:
                    if (row["type"] or "").lower() != "assistant":
                        continue
                    try:
                        d = json.loads(row["data"] or "{}")
                    except Exception:
                        continue
                    sess = by_id.get(str(row["session_id"]), {})
                    mobj = d.get("model")
                    if isinstance(mobj, dict):
                        m_id = str(mobj.get("id") or mobj.get("modelID") or arm["model"])
                    else:
                        m_id = str(d.get("modelID") or d.get("model") or "")
                        if not m_id:
                            sm = sess.get("model") or ""
                            try:
                                smd = json.loads(sm) if isinstance(sm, str) and sm.startswith("{") else {}
                                m_id = str(smd.get("id") or sm or arm["model"])
                            except Exception:
                                m_id = str(sm or arm["model"])
                    tok = d.get("tokens") if isinstance(d.get("tokens"), dict) else {}
                    cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {}
                    inp = int(tok.get("input") or 0)
                    cr = int(cache.get("read") or tok.get("cacheRead") or 0)
                    cw = int(cache.get("write") or tok.get("cacheWrite") or 0)
                    out = int(tok.get("output") or 0) + int(tok.get("reasoning") or 0)
                    models_used[m_id] += 1
                    total_steps_all += 1
                    total_in += inp
                    total_cache_read += cr
                    total_cache_write += cw
                    total_out += out
                    is_root = not sess.get("parent_id")
                    if is_root and not first_root_seen:
                        first_root_seen = True
                    else:
                        warm_in += inp + cr + cw
                        warm_cr += cr
                    billed_usd += compute_cost_usd(
                        m_id,
                        in_tok=inp,
                        cache_read=cr,
                        cache_write=cw,
                        out_tok=out,
                        pricing=pricing,
                    )
                db_subagents: Counter[str] = Counter()
                for row in conn.execute("SELECT data FROM session_part WHERE type = 'tool'"):
                    try:
                        d = json.loads(row["data"] or "{}")
                    except Exception:
                        continue
                    if str(d.get("tool") or d.get("name") or "").lower() == "subagent":
                        inp_t = ((d.get("state") or {}).get("input") or {})
                        tgt = str(inp_t.get("agent") or "unknown")
                        db_subagents[tgt] += 1
                if db_subagents:
                    subagent_calls = db_subagents
            finally:
                conn.close()

        # Run trusted host-side Lean 4 kernel verifier on work/Proof.lean
        ver = verify_lean_submission(
            problem_lean=task["problem_lean"],
            proof_path=work / "Proof.lean",
            lean_bin=lean_bin,
            lean_path_val=lean_path_val,
        )

        # Classify infra vs pass vs fail cleanly
        if had_api_error and total_steps_all == 0:
            outcome = "infra_error"
        elif ver["ok"]:
            outcome = "pass"
        else:
            outcome = "fail"

        denom_all = total_in + total_cache_read + total_cache_write
        cache_hit = round(100.0 * total_cache_read / denom_all, 1) if denom_all > 0 else 0.0
        warm_cache_hit = round(100.0 * warm_cr / warm_in, 1) if warm_in > 0 else 0.0

        return {
            "task": task_id,
            "arm": arm_id,
            "rep": rep,
            "outcome": outcome,
            "verified": ver["ok"],
            "verify_reason": ver["reason"],
            "axioms": ver["axioms"],
            "timed_out": timed_out,
            "rc": rc,
            "api_error": api_error_msg,
            "steps": total_steps_all or steps,
            "kids": kids,
            "subagents": dict(subagent_calls),
            "models": dict(models_used),
            "billed_usd": round(billed_usd, 4),
            "cache_hit_pct": cache_hit,
            "warm_cache_hit_pct": warm_cache_hit,
            "elapsed_sec": elapsed,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Real Lean 4 + Mathlib @scientist workstation benchmark")
    parser.add_argument("--elan-home", type=Path, default=DEFAULT_ELAN_HOME)
    parser.add_argument("--fc-dir", type=Path, default=DEFAULT_FC_DIR)
    parser.add_argument("--arms", default="sol-direct,scientist-sol,sol-only-scientist-sol,scientist-neon")
    parser.add_argument("--tasks", default=",".join(TASKS.keys()))
    parser.add_argument("--k", type=int, default=2)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=300)
    parser.add_argument("--out-dir", type=Path, default=BENCH_ROOT / "reports" / "round3-lean4-scientist")
    args = parser.parse_args()

    lean_bin = str(args.elan_home / "toolchains" / "leanprover--lean4---v4.33.1" / "bin" / "lean")
    if not Path(lean_bin).is_file():
        raise SystemExit(f"Lean 4.33.1 binary not found: {lean_bin}")
    mathlib_src = args.fc_dir / ".lake" / "packages" / "mathlib" / "Mathlib"
    if not mathlib_src.is_dir():
        raise SystemExit(f"Mathlib source dir not found: {mathlib_src}")

    env_lake = os.environ.copy()
    env_lake["ELAN_HOME"] = str(args.elan_home)
    env_lake["PATH"] = f"{args.elan_home / 'bin'}:{env_lake.get('PATH', '')}"
    lean_path_val = subprocess.check_output(
        ["lake", "env", "printenv", "LEAN_PATH"],
        cwd=args.fc_dir,
        env=env_lake,
        text=True,
    ).strip()

    arm_ids = [a.strip() for a in args.arms.split(",") if a.strip()]
    task_ids = [t.strip() for t in args.tasks.split(",") if t.strip()]
    needed_providers = sorted({p for a in arm_ids for p in ARMS[a]["auth_providers"]})
    auth_blobs = {
        prov: subprocess.check_output(["opencode", "auth", "export", prov], text=True)
        for prov in needed_providers
    }
    pricing = load_pricing()

    bin_tmp: Path | None = None
    opencode_bin = "opencode"
    cached_tar = BENCH_ROOT / ".cache" / "opencode-cli-linux-x64-2.5.1.tgz"
    if cached_tar.is_file():
        bin_tmp = Path(tempfile.mkdtemp(prefix="l4-oc251-", dir="/tmp/opencode"))
        with tarfile.open(cached_tar) as tf:
            tf.extract("package/bin/opencode", path=bin_tmp, filter="data")
        opencode_bin = str(bin_tmp / "package" / "bin" / "opencode")
        os.chmod(opencode_bin, 0o755)

    schedule = [(t, a, r) for t in task_ids for a in arm_ids for r in range(1, args.k + 1)]
    print(f"=== Running {len(schedule)} real Lean 4 v4.33.1 + Mathlib kernel-verified trials ===", flush=True)
    results: list[dict[str, Any]] = []
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futs = {
                pool.submit(
                    run_trial,
                    task_id=t,
                    arm_id=a,
                    rep=r,
                    auth_blobs=auth_blobs,
                    opencode_bin=opencode_bin,
                    lean_bin=lean_bin,
                    lean_path_val=lean_path_val,
                    mathlib_src=mathlib_src,
                    pricing=pricing,
                    timeout_sec=args.timeout,
                ): (t, a, r)
                for (t, a, r) in schedule
            }
            done = 0
            for fut in concurrent.futures.as_completed(futs):
                rec = fut.result()
                results.append(rec)
                done += 1
                print(
                    f"[{done:02d}/{len(schedule)}] {rec['task']:34s} | {rec['arm']:20s} r{rec['rep']} -> "
                    f"{rec['outcome'].upper():11s} steps={rec['steps']:2d} kids={rec['kids']} "
                    f"${rec['billed_usd']:.3f} {rec['elapsed_sec']:5.1f}s ({rec['verify_reason'][:60]})",
                    flush=True,
                )
    finally:
        if bin_tmp is not None:
            shutil.rmtree(bin_tmp, ignore_errors=True)

    results.sort(key=lambda r: (r["task"], r["arm"], r["rep"]))

    # Aggregate by arm
    by_arm: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for r in results:
        by_arm[r["arm"]].append(r)

    arm_summaries: dict[str, dict[str, Any]] = {}
    for arm_id in arm_ids:
        rows = by_arm[arm_id]
        valid = [r for r in rows if r["outcome"] != "infra_error"]
        infra = len(rows) - len(valid)
        passes = sum(1 for r in valid if r["outcome"] == "pass")
        n = len(valid)
        tot_cost = round(sum(r["billed_usd"] for r in valid), 4)
        cpp = round(tot_cost / passes, 4) if passes > 0 else None
        arm_summaries[arm_id] = {
            "label": ARMS[arm_id]["label"],
            "passes": passes,
            "valid_n": n,
            "infra_errors": infra,
            "pass_rate": round(passes / n, 4) if n else 0.0,
            "wilson_95ci": wilson_ci(passes, n),
            "total_billed_usd": tot_cost,
            "cost_per_pass_usd": cpp,
            "avg_steps": round(sum(r["steps"] for r in valid) / n, 1) if n else 0.0,
            "avg_kids": round(sum(r["kids"] for r in valid) / n, 2) if n else 0.0,
            "avg_cache_pct": round(sum(r["cache_hit_pct"] for r in valid) / n, 1) if n else 0.0,
            "avg_warm_cache_pct": round(sum(r["warm_cache_hit_pct"] for r in valid) / n, 1) if n else 0.0,
            "avg_time_sec": round(sum(r["elapsed_sec"] for r in valid) / n, 1) if n else 0.0,
        }

    summary = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "lean_version": "4.33.1",
        "mathlib_rev": "v4.33.1",
        "tasks": {k: v["title"] for k, v in TASKS.items() if k in task_ids},
        "arms": arm_summaries,
        "trials": results,
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Real Lean 4 (v4.33.1) + Mathlib `@scientist` Workstation Benchmark Report",
        "",
        f"- **Toolchain:** Lean `v4.33.1` + Mathlib `v4.33.1` (trusted host kernel + `#print axioms` verification, zero web access)",
        f"- **Tasks ({len(task_ids)}):** {', '.join(f'`{t}`' for t in task_ids)} (`k={args.k}` trials/arm)",
        "",
        "## Summary by Arm",
        "",
        "| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Avg Time |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for arm_id in arm_ids:
        s = arm_summaries[arm_id]
        ci = s["wilson_95ci"]
        ci_s = f"[{ci[0]*100:.0f}-{ci[1]*100:.0f}%]" if ci else "—"
        cpp_s = f"${s['cost_per_pass_usd']:.3f}" if s["cost_per_pass_usd"] is not None else "—"
        md.append(
            f"| {arm_id} | {s['passes']}/{s['valid_n']} ({s['pass_rate']*100:.1f}%) {ci_s} | {s['infra_errors']} | "
            f"${s['total_billed_usd']:.3f} | {cpp_s} | {s['avg_steps']:.1f} | {s['avg_kids']:.2f} | "
            f"{s['avg_cache_pct']:.1f}% ({s['avg_warm_cache_pct']:.1f}%) | {s['avg_time_sec']:.0f}s |"
        )
    md.extend(
        [
            "",
            "## Per-Task Matrix (Passes / k)",
            "",
            "| Task | " + " | ".join(arm_ids) + " |",
            "| --- | " + " | ".join("---:" for _ in arm_ids) + " |",
        ]
    )
    for t in task_ids:
        cells = []
        for a in arm_ids:
            rs = [r for r in results if r["task"] == t and r["arm"] == a]
            p = sum(1 for r in rs if r["outcome"] == "pass")
            cells.append(f"{p}/{len(rs)}")
        md.append(f"| {t} | " + " | ".join(cells) + " |")

    md.extend(
        [
            "",
            "## Per-Trial Outcomes",
            "",
            "| Task | Arm | Rep | Outcome | Steps | Kids | Subagents | Cost ($) | Cache % | Time | Axioms / Note |",
            "| --- | --- | ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | --- |",
        ]
    )
    for r in results:
        subs = ", ".join(f"{k}:{v}" for k, v in sorted(r["subagents"].items())) or "—"
        note = ", ".join(r["axioms"]) if r["verified"] else r["verify_reason"].replace("\n", " ")[:90]
        md.append(
            f"| {r['task']} | {r['arm']} | {r['rep']} | {r['outcome']} | {r['steps']} | {r['kids']} | {subs} | "
            f"${r['billed_usd']:.3f} | {r['cache_hit_pct']:.1f}% | {r['elapsed_sec']:.0f}s | {note} |"
        )
    (args.out_dir / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
