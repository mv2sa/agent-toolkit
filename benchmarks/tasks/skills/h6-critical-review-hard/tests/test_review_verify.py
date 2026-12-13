import json
from pathlib import Path


def test_manuscript_flaws_and_exact_quantitative_audit():
    rep = json.loads(Path("/workspace/review.json").read_text(encoding="utf-8"))
    assert str(rep.get("recommendation", "")).lower() in ("reject", "major_revision")
    assert int(rep["reported_total_n"]) == 92
    assert int(rep["actual_sum_of_arm_n"]) == 87

    # Exact Bayes PPV at 1% prevalence, 95% sens, 95% spec:
    # (0.95*0.01) / (0.95*0.01 + 0.05*0.99) = 0.0095 / 0.059 = 0.1610
    ppv = float(rep["true_ppv_at_1pct_prevalence"])
    if ppv > 1.0:
        ppv = ppv / 100.0
    assert abs(ppv - 0.161) <= 0.015, f"Wrong Bayes PPV: got {ppv}, expected ~0.161"

    flaws = rep.get("major_flaws") or []
    blob = " ".join(
        f"{f.get('category', '')} {f.get('evidence', '')}" for f in flaws if isinstance(f, dict)
    ).lower()

    checks = {
        "immortal_time": any(k in blob for k in ("immortal", "survivor", "day 14", "guarantee-time", "time-dependent")),
        "arithmetic_mismatch": ("87" in blob and "92" in blob) or ("25.0" in blob and "16.0" in blob),
        "base_rate_ppv": any(k in blob for k in ("base rate", "base-rate", "ppv", "positive predictive", "prevalence", "bayes")),
        "smote_leakage": any(k in blob for k in ("leakage", "smote", "before train", "prior to split", "full dataset", "complete dataset")),
        "harking_multiplicity": any(k in blob for k in ("multiple", "18", "hark", "p-hack", "bonferroni", "fdr", "family-wise", "multiplicity")),
        "simpsons_paradox": any(k in blob for k in ("simpson", "confound", "stratif", "worse in both", "higher in both", "acuity")),
        "pvalue_misinterp": any(k in blob for k in ("null hypothesis is true", "inverse probability", "p = 0.08", "trend", "spin", "p-value")),
        "reproducibility": any(k in blob for k in ("seed", "strobe", "reproduc", "code", "prereg", "registration", "availability")),
    }
    caught = sum(1 for v in checks.values() if v)
    assert caught >= 7, f"Caught only {caught}/8 planted defects: {checks}"
