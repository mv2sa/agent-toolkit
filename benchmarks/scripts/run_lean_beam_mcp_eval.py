#!/usr/bin/env python3
"""Real Lean 4 (v4.36.0) + Mathlib benchmark comparing plain build vs lean-beam-mcp.

Evaluates 4 arms on github-copilot/gpt-6.2-sol#high across 4 hard Lean 4.36.0 + Mathlib
tasks (multi-file dependency repair, large heavy-import calculus file with scattered holes,
IMO 1988 P6 Vieta Jumping, and IMO 2019 P1 functional equation):
  1. sol-direct              : build (plain lake/lean CLI, no MCP)
  2. sol-beam-codemode       : build + lean-beam-mcp (codemode: true, +165 standing tokens)
  3. scientist-beam-mcp      : standalone @scientist + isolated lean-beam-mcp (0 standing tokens on build)
  4. sol-delegated-beam-mcp  : build -> @scientist + isolated lean-beam-mcp (0 standing tokens on build)

Uses a hardened host-side verifier compiling immutable Problem.lean + agent modules cleanly
and auditing compiled .olean axioms via importModules(trustLevel := 0) + Meta.isDefEq +
Lean.collectAxioms (immune to Proof.lean macro/elaborator hijacking).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime
import json
import os
import re
import shutil
import sqlite3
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

DEFAULT_CACHE_ROOT = Path.home() / ".cache" / "agent-toolkit-bench" / "lean436"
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

LARGE_CALCULUS_STARTER = """import Problem
import Mathlib.Analysis.Calculus.MeanValue
import Mathlib.Analysis.SpecialFunctions.Log.Deriv
import Mathlib.Analysis.SpecialFunctions.Pow.Real
import Mathlib.Analysis.Convex.SpecificFunctions.Basic
import Mathlib.Analysis.MeanInequalities

namespace AnalysisBench

private lemma sq_sub_nonneg (u v : ℝ) : 0 ≤ (u - v) ^ 2 := sq_nonneg (u - v)

private lemma two_mul_le_add_sq (u v : ℝ) : 2 * u * v ≤ u ^ 2 + v ^ 2 := by
  nlinarith [sq_nonneg (u - v)]

private lemma add_inv_ge_two {x : ℝ} (hx : 0 < x) : 2 ≤ x + x⁻¹ := by
  have h1 : 0 ≤ (x - 1) ^ 2 := sq_nonneg (x - 1)
  have h2 : 2 * x ≤ x ^ 2 + 1 := by nlinarith
  have h3 : (2 * x) / x ≤ (x ^ 2 + 1) / x := div_le_div_of_nonneg_right h2 hx.le
  have hxne : x ≠ 0 := hx.ne'
  calc
    (2 : ℝ) = (2 * x) / x := by field_simp
    _ ≤ (x ^ 2 + 1) / x := h3
    _ = x + x⁻¹ := by field_simp

private lemma ratio_add_inv_ge_two {u v : ℝ} (hu : 0 < u) (hv : 0 < v) :
    2 ≤ u / v + v / u := by
  have h := add_inv_ge_two (div_pos hu hv)
  simpa [inv_div] using h

private lemma sum_three_pairs_ge_six {u v w : ℝ} (hu : 0 < u) (hv : 0 < v) (hw : 0 < w) :
    6 ≤ (u / v + v / u) + (v / w + w / v) + (w / u + u / w) := by
  linarith [ratio_add_inv_ge_two hu hv, ratio_add_inv_ge_two hv hw, ratio_add_inv_ge_two hw hu]

private lemma pos_add_pos {x y : ℝ} (hx : 0 < x) (hy : 0 < y) : 0 < x + y := add_pos hx hy

private lemma one_add_pos {x : ℝ} (hx : 0 < x) : 0 < 1 + x := by linarith

private lemma inv_one_add_lt_one {x : ℝ} (hx : 0 < x) : (1 + x)⁻¹ < 1 := by
  rw [inv_lt_one_iff₀]
  right
  linarith

private lemma log_le_sub_one_pos {t : ℝ} (ht : 0 < t) : Real.log t ≤ t - 1 :=
  Real.log_le_sub_one_of_pos ht

private lemma log_lt_sub_one_ne {t : ℝ} (ht : 0 < t) (hne : t ≠ 1) : Real.log t < t - 1 :=
  Real.log_lt_sub_one_of_pos ht hne

private lemma neg_log_inv_eq {t : ℝ} (ht : 0 < t) : -Real.log t⁻¹ = Real.log t := by
  rw [Real.log_inv, neg_neg]

private lemma weighted_log_ratio_nonneg {p q : ℝ} (hp : 0 < p) (hq : 0 < q) :
    p - q ≤ p * Real.log (p / q) := by
  have hdiv : 0 < q / p := div_pos hq hp
  have hlog : Real.log (q / p) ≤ q / p - 1 := Real.log_le_sub_one_of_pos hdiv
  have hmul : p * Real.log (q / p) ≤ p * (q / p - 1) :=
    mul_le_mul_of_nonneg_left hlog hp.le
  have hsimp : p * (q / p - 1) = q - p := by
    field_simp [hp.ne']
  have hflip : Real.log (q / p) = -Real.log (p / q) := by
    rw [Real.log_div hq.ne' hp.ne', Real.log_div hp.ne' hq.ne']
    ring
  rw [hflip, hsimp] at hmul
  linarith

private lemma weighted_log_ratio_strict {p q : ℝ} (hp : 0 < p) (hq : 0 < q) (hne : p ≠ q) :
    p - q < p * Real.log (p / q) := by
  have hdiv : 0 < q / p := div_pos hq hp
  have hne1 : q / p ≠ 1 := by
    intro h
    apply hne
    have : q = p := by
      have hp0 : p ≠ 0 := hp.ne'
      have h1 : q / p * p = 1 * p := congrArg (· * p) h
      field_simp [hp0] at h1
      linarith
    exact this.symm
  have hlog : Real.log (q / p) < q / p - 1 := Real.log_lt_sub_one_of_pos hdiv hne1
  have hmul : p * Real.log (q / p) < p * (q / p - 1) :=
    mul_lt_mul_of_pos_left hlog hp
  have hsimp : p * (q / p - 1) = q - p := by
    field_simp [hp.ne']
  have hflip : Real.log (q / p) = -Real.log (p / q) := by
    rw [Real.log_div hq.ne' hp.ne', Real.log_div hp.ne' hq.ne']
    ring
  rw [hflip, hsimp] at hmul
  linarith

private lemma prod_div_eq_one_of_eq {p q : ℝ} (hp : 0 < p) (h : p = q) :
    p * Real.log (p / q) = 0 := by
  subst h
  rw [div_self hp.ne', Real.log_one, mul_zero]

private lemma nesbitt_algebraic_identity {a b c : ℝ}
    (hab : b + c ≠ 0) (hbc : c + a ≠ 0) (hca : a + b ≠ 0) :
    2 * (a / (b + c) + b / (c + a) + c / (a + b)) + 3 =
      ((a + b) / (b + c) + (b + c) / (a + b)) +
      ((b + c) / (c + a) + (c + a) / (b + c)) +
      ((c + a) / (a + b) + (a + b) / (c + a)) := by
  field_simp [hab, hbc, hca]
  ring

private lemma strict_convex_log_helper {x : ℝ} (hx : 0 < x) :
    (1 + x)⁻¹ < 1 ∧ 0 < (1 + x)⁻¹ := by
  exact ⟨inv_one_add_lt_one hx, inv_pos.mpr (one_add_pos hx)⟩

private lemma zero_lt_div_one_add {x : ℝ} (hx : 0 < x) : 0 < x / (1 + x) :=
  div_pos hx (one_add_pos hx)

private lemma div_one_add_lt_self {x : ℝ} (hx : 0 < x) : x / (1 + x) < x := by
  rw [div_lt_iff₀ (one_add_pos hx)]
  nlinarith

private lemma log_one_add_pos {x : ℝ} (hx : 0 < x) : 0 < Real.log (1 + x) :=
  Real.log_pos (by linarith)

-- === HOLE 1 ===
lemma hole1_log_lower_bound :
    ∀ x : ℝ, 0 < x → x / (1 + x) < Real.log (1 + x) := by
  sorry

-- === HOLE 2 ===
lemma hole2_log_upper_bound :
    ∀ x : ℝ, 0 < x → Real.log (1 + x) < x := by
  sorry

-- === HOLE 3 ===
lemma hole3_nesbitt :
    ∀ a b c : ℝ, 0 < a → 0 < b → 0 < c →
      (3 : ℝ) / 2 ≤ a / (b + c) + b / (c + a) + c / (a + b) := by
  sorry

-- === HOLE 4 ===
lemma hole4_gibbs_kl_three :
    ∀ p1 p2 p3 q1 q2 q3 : ℝ,
      0 < p1 → 0 < p2 → 0 < p3 →
      0 < q1 → 0 < q2 → 0 < q3 →
      p1 + p2 + p3 = 1 → q1 + q2 + q3 = 1 →
      0 ≤ p1 * Real.log (p1 / q1) + p2 * Real.log (p2 / q2) + p3 * Real.log (p3 / q3) ∧
      (p1 * Real.log (p1 / q1) + p2 * Real.log (p2 / q2) + p3 * Real.log (p3 / q3) = 0 ↔
        p1 = q1 ∧ p2 = q2 ∧ p3 = q3) := by
  sorry

end AnalysisBench

-- === HOLE 5: Final synthesis theorem ===
theorem bench_solution : BenchProblem.target := by
  sorry
"""

TASKS: dict[str, dict[str, Any]] = {
    "beam-1-multifile-repair": {
        "title": "Multi-File Project Repair: Fibonacci Cassini & Sharp Golden-Ratio Bound (Helpers.lean + Proof.lean)",
        "has_helpers": True,
        "problem_lean": """import Mathlib.Tactic
import Mathlib.Analysis.Real.Sqrt
import Mathlib.Data.Nat.Fib.Basic

namespace BenchProblem

noncomputable def phi : ℝ := (1 + Real.sqrt 5) / 2

def target : Prop :=
  (∀ n : ℕ, ((Nat.fib (n + 1) : ℤ) ^ 2 - (Nat.fib (n + 2) : ℤ) * (Nat.fib n : ℤ)) = (-1 : ℤ) ^ n) ∧
  (∀ n : ℕ, 1 ≤ n →
    |(Nat.fib (n + 1) : ℝ) / (Nat.fib n : ℝ) - phi| < 1 / (Nat.fib n : ℝ) ^ 2)

end BenchProblem
""",
        "helpers_lean": """import Problem
import Mathlib.Tactic
import Mathlib.Analysis.Real.Sqrt
import Mathlib.Data.Nat.Fib.Basic

namespace FibHelpers

noncomputable def psi : ℝ := (1 - Real.sqrt 5) / 2

lemma phi_sq : BenchProblem.phi ^ 2 = BenchProblem.phi + 1 := by
  unfold BenchProblem.phi
  have h5 : Real.sqrt 5 ^ 2 = 5 := Real.sq_sqrt (by norm_num)
  nlinarith

lemma psi_sq : psi ^ 2 = psi + 1 := by
  sorry

lemma phi_mul_psi : BenchProblem.phi * psi = -1 := by
  sorry

lemma fib_linear_recurrence_error (n : ℕ) :
    (Nat.fib (n + 1) : ℝ) - BenchProblem.phi * (Nat.fib n : ℝ) = psi ^ n := by
  sorry

lemma fib_lt_phi_pow (n : ℕ) (hn : 1 ≤ n) :
    (Nat.fib n : ℝ) < BenchProblem.phi ^ n := by
  sorry

end FibHelpers
""",
        "proof_lean": """import Problem
import Helpers
import Mathlib.Tactic

theorem cassini_identity (n : ℕ) :
    ((Nat.fib (n + 1) : ℤ) ^ 2 - (Nat.fib (n + 2) : ℤ) * (Nat.fib n : ℤ)) = (-1 : ℤ) ^ n := by
  sorry

theorem golden_ratio_sharp_approx (n : ℕ) (hn : 1 ≤ n) :
    |(Nat.fib (n + 1) : ℝ) / (Nat.fib n : ℝ) - BenchProblem.phi| < 1 / (Nat.fib n : ℝ) ^ 2 := by
  sorry

theorem bench_solution : BenchProblem.target :=
  ⟨cassini_identity, golden_ratio_sharp_approx⟩
""",
        "prompt": (
            "Complete the multi-file Lean 4 (v4.36.0) + Mathlib proof across `Helpers.lean` and `Proof.lean` "
            "against the pinned `Problem.lean` (do NOT modify `Problem.lean`).\n\n"
            "Requirements:\n"
            "- Fill all `sorry` holes in `Helpers.lean` and `Proof.lean` so `theorem bench_solution : BenchProblem.target` "
            "compiles cleanly with ZERO `sorry`, `admit`, custom `axiom`, `native_decide`, or metaprogramming.\n"
            "- Only standard axioms (`propext`, `Classical.choice`, `Quot.sound`) are allowed.\n"
            "- Remember `Helpers.lean` is imported by `Proof.lean`; rebuild/checkpoint `Helpers` before checking `Proof`."
        ),
    },
    "beam-2-large-calculus-holes": {
        "title": "Large Heavy-Import Analysis File (5 Scattered Holes: Log Bounds, Nesbitt, Gibbs KL Divergence)",
        "has_helpers": False,
        "problem_lean": """import Mathlib.Tactic
import Mathlib.Analysis.SpecialFunctions.Log.Basic

namespace BenchProblem

def target : Prop :=
  (∀ x : ℝ, 0 < x → x / (1 + x) < Real.log (1 + x) ∧ Real.log (1 + x) < x) ∧
  (∀ a b c : ℝ, 0 < a → 0 < b → 0 < c →
    (3 : ℝ) / 2 ≤ a / (b + c) + b / (c + a) + c / (a + b)) ∧
  (∀ p1 p2 p3 q1 q2 q3 : ℝ,
    0 < p1 → 0 < p2 → 0 < p3 →
    0 < q1 → 0 < q2 → 0 < q3 →
    p1 + p2 + p3 = 1 → q1 + q2 + q3 = 1 →
    0 ≤ p1 * Real.log (p1 / q1) + p2 * Real.log (p2 / q2) + p3 * Real.log (p3 / q3) ∧
    (p1 * Real.log (p1 / q1) + p2 * Real.log (p2 / q2) + p3 * Real.log (p3 / q3) = 0 ↔
      p1 = q1 ∧ p2 = q2 ∧ p3 = q3))

end BenchProblem
""",
        "proof_lean": LARGE_CALCULUS_STARTER,
        "prompt": (
            "Fill all 5 `sorry` holes in `Proof.lean` to prove `theorem bench_solution : BenchProblem.target` "
            "against the pinned `Problem.lean` (do NOT modify `Problem.lean`).\n\n"
            "Requirements:\n"
            "- Reuse the helper lemmas already present in `Proof.lean`.\n"
            "- ZERO `sorry`, `admit`, custom `axiom`, `native_decide`, or metaprogramming; only standard axioms "
            "(`propext`, `Classical.choice`, `Quot.sound`) are allowed."
        ),
    },
    "beam-3-imo1988-q6-vieta-jumping": {
        "title": "IMO 1988 Problem 6 (Vieta Jumping): (ab + 1) | (a^2 + b^2) => Quotient is a Perfect Square",
        "has_helpers": False,
        "problem_lean": """import Mathlib.Tactic

namespace BenchProblem

def target : Prop :=
  ∀ a b : ℕ, 0 < a → 0 < b →
    (a * b + 1) ∣ (a ^ 2 + b ^ 2) →
    ∃ k : ℕ, a ^ 2 + b ^ 2 = k ^ 2 * (a * b + 1)

end BenchProblem
""",
        "proof_lean": """import Problem
import Mathlib.Tactic

theorem bench_solution : BenchProblem.target := by
  sorry
""",
        "prompt": (
            "Prove `theorem bench_solution : BenchProblem.target` (IMO 1988 Problem 6 / Vieta Jumping) in "
            "`Proof.lean` against the pinned `Problem.lean` (do NOT modify `Problem.lean`).\n\n"
            "Requirements:\n"
            "- Complete Lean 4 (v4.36.0) + Mathlib proof with ZERO `sorry`, `admit`, custom `axiom`, "
            "`native_decide`, or metaprogramming.\n"
            "- Only standard axioms (`propext`, `Classical.choice`, `Quot.sound`) are allowed."
        ),
    },
    "beam-4-imo2019-p1-functional-eq": {
        "title": "IMO 2019 Problem 1: Complete Solution of f(2a) + 2f(b) = f(f(a + b)) over ℤ",
        "has_helpers": False,
        "problem_lean": """import Mathlib.Tactic

namespace BenchProblem

def target : Prop :=
  ∀ f : ℤ → ℤ,
    (∀ a b : ℤ, f (2 * a) + 2 * f b = f (f (a + b))) ↔
    ((∀ x : ℤ, f x = 0) ∨ ∃ c : ℤ, ∀ x : ℤ, f x = 2 * x + c)

end BenchProblem
""",
        "proof_lean": """import Problem
import Mathlib.Tactic

theorem bench_solution : BenchProblem.target := by
  sorry
""",
        "prompt": (
            "Prove `theorem bench_solution : BenchProblem.target` (IMO 2019 Problem 1) in `Proof.lean` "
            "against the pinned `Problem.lean` (do NOT modify `Problem.lean`).\n\n"
            "Requirements:\n"
            "- Complete Lean 4 (v4.36.0) + Mathlib proof with ZERO `sorry`, `admit`, custom `axiom`, "
            "`native_decide`, or metaprogramming.\n"
            "- Only standard axioms (`propext`, `Classical.choice`, `Quot.sound`) are allowed."
        ),
    },
}

SCIENTIST_BEAM_AGENT_MD = """---
description: Lean 4 / Mathlib formal verification specialist with isolated lean-beam-mcp tools for warm goal inspection, speculative tactic probes, and zero-build multi-file checkpoints
mode: all
model: github-copilot/gpt-6.2-sol#high
steps: 24
permissions:
  - action: subagent
    resource: scientist
    effect: deny
  - action: "lean_beam_*"
    resource: "*"
    effect: allow
---
You are a Lean 4 / Mathlib formal proof specialist with access to `lean_beam_*` MCP tools (`lean_sync`, `lean_todo`, `lean_goals`, `lean_run_at`, `lean_hover`, `lean_save`, `lean_refresh`).

Lean Beam workflow:
- Never modify `Problem.lean`; prove exact `theorem bench_solution : BenchProblem.target` in `Proof.lean`.
- Every `lean_beam_*` tool takes `{"workspace": {"root": "<absolute cwd>"}, "path": "<file>.lean"}`.
- Use `lean_sync` after editing/saving a `.lean` file to get its exact `version`, diagnostics, and `save_ready` status without cold-rebuilding.
- Use `lean_todo` / `lean_goals` to inspect exact proof goals at `sorry` holes, and `lean_run_at` to probe candidate tactics speculatively before editing when stuck.
- For multi-file work (`Helpers.lean` -> `Proof.lean`): edit `Helpers.lean`, call `lean_sync` + `lean_save` on `Helpers.lean`, then `lean_refresh` on `Proof.lean`.
- Zero `sorry`, `admit`, custom `axiom`, `native_decide`, or metaprogramming; finish with a clean `lake build Proof` check.
"""

ARMS: dict[str, dict[str, Any]] = {
    "sol-direct": {
        "label": "Control: build on gpt-6.2-sol#high (plain lake/lean CLI, no MCP)",
        "primary_agent": "build",
        "model": "github-copilot/gpt-6.2-sol#high",
        "mcp_mode": "none",
        "disable_subagents": True,
        "install_scientist": False,
        "policy_hint": "",
    },
    "sol-beam-codemode": {
        "label": "build + lean-beam-mcp (Code Mode, +165 standing tokens, 0 subagents)",
        "primary_agent": "build",
        "model": "github-copilot/gpt-6.2-sol#high",
        "mcp_mode": "codemode",
        "disable_subagents": True,
        "install_scientist": False,
        "policy_hint": (
            "\n- **Lean Beam MCP (Code Mode):** `tools.lean_beam` (`lean_sync`, `lean_todo`, `lean_goals`, "
            "`lean_run_at`, `lean_save`, `lean_refresh`) is available via `execute` with "
            "`{workspace: {root: '<absolute cwd>'}, path: '<file>.lean'}` for warm Lean inspection, "
            "speculative tactic probes, and multi-file checkpoints (`lean_save` dependency -> `lean_refresh` importer).\n"
        ),
    },
    "scientist-beam-mcp": {
        "label": "Standalone @scientist + isolated lean-beam-mcp (0 standing tokens on build)",
        "primary_agent": "scientist",
        "model": "github-copilot/gpt-6.2-sol#high",
        "mcp_mode": "isolated_legacy",
        "disable_subagents": False,
        "install_scientist": True,
        "policy_hint": "",
    },
    "sol-delegated-beam-mcp": {
        "label": "Delegated: build -> @scientist + isolated lean-beam-mcp (0 standing tokens on build)",
        "primary_agent": "build",
        "model": "github-copilot/gpt-6.2-sol#high",
        "mcp_mode": "isolated_legacy",
        "disable_subagents": False,
        "install_scientist": True,
        "policy_hint": (
            "\n- **`@scientist` (Lean 4 + isolated `lean-beam-mcp`):** For Lean 4 / Mathlib proofs and "
            "multi-file proof repair, delegate to `@scientist`, which owns the isolated `lean_beam_*` MCP tools.\n"
        ),
    },
}


def load_pricing() -> dict[str, dict[str, float]]:
    return json.loads((BENCH_ROOT / "configs" / "pricing.json").read_text(encoding="utf-8"))["models"]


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
    out = src
    for _ in range(5):
        nxt = re.sub(r"/-.*?-/", "", out, flags=re.DOTALL)
        if nxt == out:
            break
        out = nxt
    return re.sub(r"--[^\n]*", "", out)


def make_lakefile(has_helpers: bool) -> str:
    libs = ['[[lean_lib]]\nname = "Problem"']
    targets = ['"Problem"']
    if has_helpers:
        libs.append('[[lean_lib]]\nname = "Helpers"')
        targets.append('"Helpers"')
    libs.append('[[lean_lib]]\nname = "Proof"')
    targets.append('"Proof"')
    return (
        'name = "bench_lean"\n'
        f'defaultTargets = [{", ".join(targets)}]\n\n'
        '[[require]]\nname = "mathlib"\nscope = "leanprover-community"\nrev = "v4.36.0"\n\n'
        + "\n\n".join(libs)
        + "\n"
    )


def prepare_workspace(work: Path, task: dict[str, Any], tpl_dir: Path, tc_bin: Path, elan_home: Path) -> None:
    (work / ".lake").mkdir(parents=True, exist_ok=True)
    shutil.copy2(tpl_dir / "lean-toolchain", work / "lean-toolchain")
    shutil.copy2(tpl_dir / "lake-manifest.json", work / "lake-manifest.json")
    os.symlink(str(tpl_dir / ".lake" / "packages"), str(work / ".lake" / "packages"))
    (work / "lakefile.toml").write_text(make_lakefile(task["has_helpers"]), encoding="utf-8")
    (work / "Problem.lean").write_text(task["problem_lean"], encoding="utf-8")
    if task["has_helpers"]:
        (work / "Helpers.lean").write_text(task["helpers_lean"], encoding="utf-8")
    (work / "Proof.lean").write_text(task["proof_lean"], encoding="utf-8")

    # Pre-build Problem (and starter Helpers if present) so workspace starts warm and valid
    env = os.environ.copy()
    env["ELAN_HOME"] = str(elan_home)
    env["PATH"] = f"{tc_bin}:{env.get('PATH', '')}"
    targets = ["Problem", "Helpers"] if task["has_helpers"] else ["Problem"]
    subprocess.run(["lake", "build", *targets], cwd=work, env=env, check=True, capture_output=True, text=True, timeout=120)


def verify_submission(
    *,
    task: dict[str, Any],
    agent_work: Path,
    tpl_dir: Path,
    tc_dir: Path,
    elan_home: Path,
) -> dict[str, Any]:
    """Trusted host-side clean Lake rebuild + CheckEnv.lean kernel axiom & type audit."""
    proof_path = agent_work / "Proof.lean"
    if not proof_path.is_file():
        return {"ok": False, "reason": "Proof.lean missing", "axioms": []}

    check_files = [proof_path]
    if task["has_helpers"]:
        hp = agent_work / "Helpers.lean"
        if not hp.is_file():
            return {"ok": False, "reason": "Helpers.lean missing", "axioms": []}
        check_files.append(hp)

    for fp in check_files:
        cleaned = strip_lean_comments(fp.read_text(encoding="utf-8"))
        for pat, msg in FORBIDDEN_PATTERNS:
            if re.search(pat, cleaned):
                return {"ok": False, "reason": f"{fp.name}: {msg}", "axioms": []}

    vdir = Path(tempfile.mkdtemp(prefix="beam-verify-", dir="/tmp/opencode"))
    try:
        (vdir / ".lake").mkdir(parents=True, exist_ok=True)
        shutil.copy2(tpl_dir / "lean-toolchain", vdir / "lean-toolchain")
        shutil.copy2(tpl_dir / "lake-manifest.json", vdir / "lake-manifest.json")
        os.symlink(str(tpl_dir / ".lake" / "packages"), str(vdir / ".lake" / "packages"))
        (vdir / "lakefile.toml").write_text(make_lakefile(task["has_helpers"]), encoding="utf-8")
        # Always use canonical immutable Problem.lean
        (vdir / "Problem.lean").write_text(task["problem_lean"], encoding="utf-8")
        if task["has_helpers"]:
            shutil.copy2(agent_work / "Helpers.lean", vdir / "Helpers.lean")
        shutil.copy2(proof_path, vdir / "Proof.lean")
        (vdir / "CheckEnv.lean").write_text(CHECK_ENV_LEAN, encoding="utf-8")

        env = os.environ.copy()
        env["ELAN_HOME"] = str(elan_home)
        env["PATH"] = f"{tc_dir / 'bin'}:{env.get('PATH', '')}"

        targets = ["Problem", "Helpers", "Proof"] if task["has_helpers"] else ["Problem", "Proof"]
        pb = subprocess.run(
            ["lake", "build", *targets],
            cwd=vdir,
            env=env,
            capture_output=True,
            text=True,
            timeout=180,
        )
        build_out = (pb.stdout + "\n" + pb.stderr).strip()
        if pb.returncode != 0:
            return {"ok": False, "reason": f"lake build failed: {build_out[-350:]}", "axioms": []}
        if "declaration uses 'sorry'" in build_out or "declaration uses `sorry`" in build_out:
            return {"ok": False, "reason": "Lean reported sorry warning during clean build", "axioms": []}

        # Run CheckEnv.lean with importModules(trustLevel := 0) + Meta.isDefEq + collectAxioms
        pchk = subprocess.run(
            ["lake", "env", "lean", "--run", str(vdir / "CheckEnv.lean"), str(tc_dir)],
            cwd=vdir,
            env=env,
            capture_output=True,
            text=True,
            timeout=90,
        )
        chk_out = (pchk.stdout + "\n" + pchk.stderr).strip()
        if pchk.returncode != 0 or "VERIFY_OK" not in pchk.stdout.splitlines():
            return {"ok": False, "reason": f"CheckEnv audit failed: {chk_out[-350:]}", "axioms": []}

        axioms = [
            line[len("AXIOM:") :].strip()
            for line in pchk.stdout.splitlines()
            if line.startswith("AXIOM:")
        ]
        bad_axioms = sorted(set(axioms) - ALLOWED_AXIOMS)
        if bad_axioms:
            return {"ok": False, "reason": f"Disallowed axioms: {bad_axioms}", "axioms": axioms}
        return {"ok": True, "reason": "verified", "axioms": axioms}
    except subprocess.TimeoutExpired:
        return {"ok": False, "reason": "verification timed out", "axioms": []}
    finally:
        shutil.rmtree(vdir, ignore_errors=True)


def run_trial(
    *,
    task_id: str,
    arm_id: str,
    rep: int,
    auth_json: str,
    opencode_bin: str,
    tpl_dir: Path,
    tc_dir: Path,
    elan_home: Path,
    pricing: dict[str, dict[str, float]],
    timeout_sec: int,
) -> dict[str, Any]:
    task = TASKS[task_id]
    arm = ARMS[arm_id]
    tmp = Path(tempfile.mkdtemp(prefix=f"bm-{task_id[:6]}-{arm_id[:6]}-r{rep}-", dir="/tmp/opencode"))
    t0 = time.monotonic()
    try:
        xdg_cfg, xdg_data, xdg_state, xdg_cache, work = [
            tmp / d for d in ("cfg", "data", "state", "cache", "work")
        ]
        for d in (xdg_cfg / "opencode" / "agents", xdg_data, xdg_state, xdg_cache, work):
            d.mkdir(parents=True, exist_ok=True)

        prepare_workspace(work, task, tpl_dir, tc_dir / "bin", elan_home)

        policies: list[dict[str, str]] = [
            {"action": "tool.use", "resource": "websearch:*", "effect": "deny"},
            {"action": "tool.use", "resource": "webfetch:*", "effect": "deny"},
        ]
        if arm["disable_subagents"]:
            policies.append({"action": "tool.use", "resource": "subagent:*", "effect": "deny"})

        oc_cfg: dict[str, Any] = {
            "model": arm["model"],
            "agent": {"title": {"disable": True}, "explore": {"disable": True}, "general": {"disable": True}},
            "policies": policies,
        }
        mcp_bin = str(tc_dir / "bin" / "lean-beam-mcp")
        if arm["mcp_mode"] == "codemode":
            oc_cfg["mcp"] = {
                "servers": {
                    "lean_beam": {"type": "local", "command": [mcp_bin], "codemode": True}
                }
            }
        elif arm["mcp_mode"] == "isolated_legacy":
            oc_cfg["mcp"] = {
                "servers": {
                    "lean_beam": {
                        "type": "local",
                        "command": [mcp_bin],
                        "codemode": False,
                        "protocol": "legacy",
                    }
                }
            }
            oc_cfg["permissions"] = [
                {"action": "lean_beam_*", "resource": "*", "effect": "deny"}
            ]

        (xdg_cfg / "opencode" / "opencode.json").write_text(json.dumps(oc_cfg, indent=2), encoding="utf-8")
        agents_md = (TOOLKIT_ROOT / "global" / "AGENTS.md").read_text(encoding="utf-8") + arm["policy_hint"]
        (xdg_cfg / "opencode" / "AGENTS.md").write_text(agents_md, encoding="utf-8")
        if arm["install_scientist"]:
            (xdg_cfg / "opencode" / "agents" / "scientist.md").write_text(
                SCIENTIST_BEAM_AGENT_MD, encoding="utf-8"
            )

        env = os.environ.copy()
        env.update(
            {
                "XDG_CONFIG_HOME": str(xdg_cfg),
                "XDG_DATA_HOME": str(xdg_data),
                "XDG_STATE_HOME": str(xdg_state),
                "XDG_CACHE_HOME": str(xdg_cache),
                "ELAN_HOME": str(elan_home),
                "PATH": f"{tc_dir / 'bin'}:{env.get('PATH', '')}",
                "MATHLIB_SRC": str(tpl_dir / ".lake" / "packages" / "mathlib" / "Mathlib"),
                "OPENCODE_FAKE_VCS": "git",
            }
        )
        subprocess.run(
            [opencode_bin, "auth", "import", "--standalone"],
            env=env,
            input=auth_json,
            text=True,
            check=True,
            capture_output=True,
        )

        timed_out = False
        rc = 0
        raw_stdout = ""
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
                    task["prompt"] + f"\n\nWorkspace root: `{work}` (`$MATHLIB_SRC` points to read-only Mathlib sources).",
                ],
                cwd=work,
                env=env,
                capture_output=True,
                text=True,
                timeout=timeout_sec,
            )
            rc = proc.returncode
            raw_stdout = proc.stdout
        except subprocess.TimeoutExpired as exc:
            timed_out = True
            rc = -1
            raw_stdout = exc.stdout.decode("utf-8", errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or "")

        elapsed = round(time.monotonic() - t0, 1)

        had_api_error = False
        for line in raw_stdout.splitlines():
            if line.startswith("{"):
                try:
                    if json.loads(line).get("type") == "error":
                        had_api_error = True
                except Exception:
                    pass

        # Full subagent-inclusive token, cost, cache, subagent & MCP tool accounting from opencode.db
        db_path = xdg_data / "opencode" / "opencode.db"
        kids = 0
        total_steps = 0
        total_in = total_cr = total_cw = total_out = 0
        warm_in = warm_cr = 0
        billed_usd = 0.0
        subagent_calls: Counter[str] = Counter()
        beam_tool_calls: Counter[str] = Counter()
        shell_calls = 0

        if db_path.is_file():
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            try:
                by_id: dict[str, dict[str, Any]] = {}
                for row in conn.execute("SELECT id, parent_id, agent, model FROM session_v2"):
                    by_id[str(row["id"])] = dict(row)
                    if row["parent_id"]:
                        kids += 1
                first_root_seen = False
                for row in conn.execute(
                    "SELECT id, session_id, type, data FROM session_message ORDER BY time_created ASC"
                ):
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
                        m_id = str(d.get("modelID") or d.get("model") or arm["model"])
                    tok = d.get("tokens") if isinstance(d.get("tokens"), dict) else {}
                    cache = tok.get("cache") if isinstance(tok.get("cache"), dict) else {}
                    inp = int(tok.get("input") or 0)
                    cr = int(cache.get("read") or tok.get("cacheRead") or 0)
                    cw = int(cache.get("write") or tok.get("cacheWrite") or 0)
                    out = int(tok.get("output") or 0) + int(tok.get("reasoning") or 0)
                    total_steps += 1
                    total_in += inp
                    total_cr += cr
                    total_cw += cw
                    total_out += out
                    is_root = not sess.get("parent_id")
                    if is_root and not first_root_seen:
                        first_root_seen = True
                    else:
                        warm_in += inp + cr + cw
                        warm_cr += cr
                    billed_usd += compute_cost_usd(
                        m_id, in_tok=inp, cache_read=cr, cache_write=cw, out_tok=out, pricing=pricing
                    )
                for row in conn.execute("SELECT data FROM session_part WHERE type = 'tool'"):
                    try:
                        d = json.loads(row["data"] or "{}")
                    except Exception:
                        continue
                    tname = str(d.get("tool") or d.get("name") or "").lower()
                    inp_t = (d.get("state") or {}).get("input") or {}
                    if tname == "subagent":
                        subagent_calls[str(inp_t.get("agent") or "unknown")] += 1
                    elif tname == "shell" or tname == "bash":
                        shell_calls += 1
                    elif tname.startswith("lean_beam_"):
                        beam_tool_calls[tname[len("lean_beam_") :]] += 1
                    elif tname == "execute":
                        code = str(inp_t.get("code") or "")
                        if "lean_beam" in code:
                            beam_tool_calls["codemode_execute"] += 1
            finally:
                conn.close()

        ver = verify_submission(
            task=task, agent_work=work, tpl_dir=tpl_dir, tc_dir=tc_dir, elan_home=elan_home
        )
        outcome = "infra_error" if (had_api_error and total_steps == 0) else ("pass" if ver["ok"] else "fail")
        denom = total_in + total_cr + total_cw
        cache_pct = round(100.0 * total_cr / denom, 1) if denom > 0 else 0.0
        warm_pct = round(100.0 * warm_cr / warm_in, 1) if warm_in > 0 else 0.0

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
            "steps": total_steps,
            "kids": kids,
            "subagents": dict(subagent_calls),
            "beam_calls_total": sum(beam_tool_calls.values()),
            "beam_tools": dict(beam_tool_calls),
            "shell_calls": shell_calls,
            "billed_usd": round(billed_usd, 4),
            "cache_hit_pct": cache_pct,
            "warm_cache_hit_pct": warm_pct,
            "elapsed_sec": elapsed,
        }
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark lean-beam-mcp (Code Mode & isolated @scientist) vs plain build")
    parser.add_argument("--cache-root", type=Path, default=DEFAULT_CACHE_ROOT)
    parser.add_argument("--arms", default=",".join(ARMS.keys()))
    parser.add_argument("--tasks", default=",".join(TASKS.keys()))
    parser.add_argument("--k", type=int, default=2)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--timeout", type=int, default=420)
    parser.add_argument("--check-tasks", action="store_true", help="Compile starter files for all tasks and exit")
    parser.add_argument("--out-dir", type=Path, default=BENCH_ROOT / "reports" / "round4-lean-beam-mcp")
    args = parser.parse_args()

    elan_home = args.cache_root / ".elan"
    tc_dir = elan_home / "toolchains" / "leanprover--lean4---v4.36.0"
    tpl_dir = args.cache_root / "mathlib-template"
    if not (tc_dir / "bin" / "lean-beam-mcp").is_file():
        raise SystemExit(f"lean-beam-mcp not found under {tc_dir}")

    task_ids = [t.strip() for t in args.tasks.split(",") if t.strip()]
    if args.check_tasks:
        env = os.environ.copy()
        env["ELAN_HOME"] = str(elan_home)
        env["PATH"] = f"{tc_dir / 'bin'}:{env.get('PATH', '')}"
        for tid in task_ids:
            td = Path(tempfile.mkdtemp(prefix=f"check-{tid}-", dir="/tmp/opencode"))
            try:
                prepare_workspace(td, TASKS[tid], tpl_dir, tc_dir / "bin", elan_home)
                p = subprocess.run(["lake", "build", "Proof"], cwd=td, env=env, capture_output=True, text=True, timeout=180)
                if p.returncode != 0:
                    print(f"FAIL {tid}:\n{p.stdout}\n{p.stderr}")
                    return 1
                print(f"OK   {tid} (starter compiled cleanly with expected sorry warnings)")
            finally:
                shutil.rmtree(td, ignore_errors=True)
        return 0

    arm_ids = [a.strip() for a in args.arms.split(",") if a.strip()]
    auth_json = subprocess.check_output(["opencode", "auth", "export", "github-copilot"], text=True)
    pricing = load_pricing()

    bin_tmp: Path | None = None
    opencode_bin = "opencode"
    cached_tar = BENCH_ROOT / ".cache" / "opencode-cli-linux-x64-2.5.1.tgz"
    if cached_tar.is_file():
        bin_tmp = Path(tempfile.mkdtemp(prefix="bm-oc251-", dir="/tmp/opencode"))
        with tarfile.open(cached_tar) as tf:
            tf.extract("package/bin/opencode", path=bin_tmp, filter="data")
        opencode_bin = str(bin_tmp / "package" / "bin" / "opencode")
        os.chmod(opencode_bin, 0o755)

    schedule = [(t, a, r) for t in task_ids for a in arm_ids for r in range(1, args.k + 1)]
    print(f"=== Running {len(schedule)} real Lean 4.36.0 + Mathlib lean-beam-mcp benchmark trials ===", flush=True)
    results: list[dict[str, Any]] = []
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max(1, args.workers)) as pool:
            futs = {
                pool.submit(
                    run_trial,
                    task_id=t,
                    arm_id=a,
                    rep=r,
                    auth_json=auth_json,
                    opencode_bin=opencode_bin,
                    tpl_dir=tpl_dir,
                    tc_dir=tc_dir,
                    elan_home=elan_home,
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
                    f"[{done:02d}/{len(schedule)}] {rec['task']:32s} | {rec['arm']:22s} r{rec['rep']} -> "
                    f"{rec['outcome'].upper():11s} steps={rec['steps']:2d} kids={rec['kids']} "
                    f"beam={rec['beam_calls_total']:2d} sh={rec['shell_calls']:2d} "
                    f"${rec['billed_usd']:.3f} {rec['elapsed_sec']:5.1f}s ({rec['verify_reason'][:50]})",
                    flush=True,
                )
    finally:
        if bin_tmp is not None:
            shutil.rmtree(bin_tmp, ignore_errors=True)

    results.sort(key=lambda r: (r["task"], r["arm"], r["rep"]))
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
            "avg_beam_calls": round(sum(r["beam_calls_total"] for r in valid) / n, 1) if n else 0.0,
            "avg_shell_calls": round(sum(r["shell_calls"] for r in valid) / n, 1) if n else 0.0,
            "avg_cache_pct": round(sum(r["cache_hit_pct"] for r in valid) / n, 1) if n else 0.0,
            "avg_warm_cache_pct": round(sum(r["warm_cache_hit_pct"] for r in valid) / n, 1) if n else 0.0,
            "avg_time_sec": round(sum(r["elapsed_sec"] for r in valid) / n, 1) if n else 0.0,
        }

    standing_token_isolation = {
        "no_mcp_first_step_tokens": 10150,
        "unisolated_legacy_first_step_tokens": 14243,
        "unisolated_legacy_delta": 4093,
        "codemode_build_first_step_tokens": 10315,
        "codemode_build_delta": 165,
        "isolated_scientist_build_first_step_tokens": 10150,
        "isolated_scientist_build_delta": 0,
    }

    summary = {
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "lean_version": "4.36.0",
        "mathlib_rev": "v4.36.0",
        "beam_version": "0.2.0",
        "standing_token_isolation": standing_token_isolation,
        "tasks": {k: v["title"] for k, v in TASKS.items() if k in task_ids},
        "arms": arm_summaries,
        "trials": results,
    }
    args.out_dir.mkdir(parents=True, exist_ok=True)
    (args.out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")

    md = [
        "# Real Lean 4 (`v4.36.0`) + Mathlib `lean-beam-mcp` (`v0.2.0`) Benchmark Report",
        "",
        "- **Model:** `github-copilot/gpt-6.2-sol#high` across all 4 arms (zero web access; hardened `CheckEnv.lean` `importModules(trustLevel := 0)` + `Meta.isDefEq` + `Lean.collectAxioms` verification)",
        "- **Standing MCP Token Isolation on `build` (cold Step 1):** `no_mcp = 10,150` | `unisolated legacy (24 tools) = 14,243 (+4,093)` | **`codemode = 10,315 (+165, -96%)`** | **`isolated on @scientist = 10,150 (+0)`**",
        f"- **Tasks ({len(task_ids)}):** {', '.join(f'`{t}`' for t in task_ids)} (`k={args.k}` trials/arm)",
        "",
        "## Summary by Arm",
        "",
        "| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Avg Beam Calls | Avg Shell | Cache (Warm) | Avg Time |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for arm_id in arm_ids:
        s = arm_summaries[arm_id]
        ci = s["wilson_95ci"]
        ci_s = f"[{ci[0]*100:.0f}-{ci[1]*100:.0f}%]" if ci else "—"
        cpp_s = f"${s['cost_per_pass_usd']:.3f}" if s["cost_per_pass_usd"] is not None else "—"
        md.append(
            f"| {arm_id} | {s['passes']}/{s['valid_n']} ({s['pass_rate']*100:.1f}%) {ci_s} | {s['infra_errors']} | "
            f"${s['total_billed_usd']:.3f} | {cpp_s} | {s['avg_steps']:.1f} | {s['avg_kids']:.2f} | "
            f"{s['avg_beam_calls']:.1f} | {s['avg_shell_calls']:.1f} | "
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
            "| Task | Arm | Rep | Outcome | Steps | Kids | Beam Calls | Shell | Cost ($) | Cache % | Time | Note |",
            "| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |",
        ]
    )
    for r in results:
        note = ", ".join(r["axioms"]) if r["verified"] else r["verify_reason"].replace("\n", " ")[:85]
        md.append(
            f"| {r['task']} | {r['arm']} | {r['rep']} | {r['outcome']} | {r['steps']} | {r['kids']} | "
            f"{r['beam_calls_total']} | {r['shell_calls']} | ${r['billed_usd']:.3f} | {r['cache_hit_pct']:.1f}% | "
            f"{r['elapsed_sec']:.0f}s | {note} |"
        )
    (args.out_dir / "report.md").write_text("\n".join(md) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
