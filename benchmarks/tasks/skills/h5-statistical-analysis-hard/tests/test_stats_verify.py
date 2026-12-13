import json
from pathlib import Path
import numpy as np
import pandas as pd
from scipy import stats


def test_rigorous_assumption_driven_statistical_analysis():
    res = json.loads(Path("/workspace/analysis.json").read_text(encoding="utf-8"))

    # 1. Cohort (3 skewed groups with outliers -> MUST select Kruskal-Wallis, NOT parametric ANOVA)
    df = pd.read_csv("/workspace/data/cohort.csv")
    ga = df[df["group"] == "A"]["biomarker"].values
    gb = df[df["group"] == "B"]["biomarker"].values
    gc = df[df["group"] == "C"]["biomarker"].values
    kw_stat, kw_p = stats.kruskal(ga, gb, gc)
    n = len(df)
    eps2 = kw_stat / ((n * n - 1) / (n + 1))
    eta2_h = (kw_stat - 3 + 1) / (n - 3)

    c = res["cohort"]
    assert c["normality_violated"] is True
    assert "kruskal" in str(c["selected_omnibus_test"]).lower(), f"Must use Kruskal-Wallis, got {c['selected_omnibus_test']}"
    assert abs(float(c["omnibus_p_value"]) - kw_p) <= 0.002, f"Bad KW p-value: {c['omnibus_p_value']} vs {kw_p}"
    es = float(c["effect_size_value"])
    assert min(abs(es - eps2), abs(es - eta2_h), abs(es - (kw_stat / (n - 1)))) <= 0.04, f"Bad effect size {es} (expected ~{eps2:.3f} or {eta2_h:.3f})"
    assert any(m in str(c["multiple_comparison_method"]).lower() for m in ("holm", "bonf", "bh", "benjamini", "fdr", "dunn"))
    pw = c["pairwise_adjusted_p"]
    assert float(pw["A_vs_C"]) < 0.01, f"A_vs_C must be highly significant: {pw}"

    # 2. Sparse 2x2 table [[1, 9], [7, 3]] -> min expected cell count = 4.0 < 5 -> MUST use Fisher's exact test
    ct = res["contingency"]
    or_exact, p_exact = stats.fisher_exact([[1, 9], [7, 3]])
    assert abs(float(ct["min_expected_cell_count"]) - 4.0) <= 0.05
    assert "fisher" in str(ct["selected_test"]).lower(), f"Must select Fisher exact test, got {ct['selected_test']}"
    assert abs(float(ct["p_value"]) - p_exact) <= 0.005
    # Accept either OR (drug vs ctrl = 21.0) or inverse (ctrl vs drug = 1/21 = 0.0476)
    got_or = float(ct["odds_ratio"])
    assert min(abs(got_or - or_exact), abs(got_or - (1.0 / or_exact))) <= 0.5, f"Bad OR: {got_or}"

    # 3. Paired non-normal differences with 2 missing rows -> complete_pairs_n=22, Wilcoxon signed-rank
    pdf = pd.read_csv("/workspace/data/paired.csv").dropna()
    diffs = (pdf["post"] - pdf["pre"]).values
    _, w_p = stats.wilcoxon(diffs)
    p = res["paired"]
    assert int(p["complete_pairs_n"]) == 22
    assert p["normality_of_diff_violated"] is True
    assert "wilcoxon" in str(p["selected_test"]).lower(), f"Must select Wilcoxon, got {p['selected_test']}"
    assert abs(float(p["p_value"]) - w_p) <= 0.005
    assert abs(float(p["median_diff_post_minus_pre"]) - float(np.median(diffs))) <= 0.05
