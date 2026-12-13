import json
import math
from pathlib import Path
from statsmodels.stats.power import FTestAnovaPower, NormalIndPower, TTestIndPower
from statsmodels.stats.proportion import proportion_effectsize


def test_exact_statistical_power_calculations():
    res = json.loads(Path("/workspace/power_results.json").read_text(encoding="utf-8"))

    # Study 1: Cluster RCT (d=0.30, alpha=0.05, power=0.80, m=20, ICC=0.05, attrition=15%)
    s1 = res["study_1"]
    assert abs(float(s1["design_effect"]) - 1.95) <= 0.01, f"DEFF must be 1 + 19*0.05 = 1.95, got {s1['design_effect']}"
    n_indiv = math.ceil(TTestIndPower().solve_power(effect_size=0.30, alpha=0.05, power=0.80, alternative="two-sided"))
    # Accept either t-test (~176) or normal approx (~175) within +/- 4
    assert abs(int(s1["n_per_arm_indiv_no_attrition"]) - n_indiv) <= 4, f"Bad n_indiv: {s1}"
    # Clustered after 15% attrition:
    # Method A (inflate individuals then clusters): ceil(n_indiv * 1.95 / 0.85 / 20) = ceil(403.8 / 20) = 21 clusters/arm
    # Method B (attrition inside cluster m_eff=17 -> DEFF_eff=1.80 -> ceil(176*1.80/17)=19 clusters/arm)
    # Accept mathematically valid CRT range 19..23 clusters/arm (with df correction +1..2 clusters)
    c_arm = int(s1["clusters_per_arm_after_attrition"])
    assert 19 <= c_arm <= 24, f"clusters_per_arm_after_attrition out of valid CRT range [19..24]: {c_arm}"
    tot_enr = int(s1["total_participants_enrolled"])
    assert tot_enr >= c_arm * 2 * 18 and tot_enr <= c_arm * 2 * 22, f"total_participants_enrolled inconsistent with clusters*2*20: {tot_enr} vs {c_arm*40}"

    # Study 2: 2:1 unbalanced two-proportion test (p1=0.20, p2=0.35, alpha=0.05, power=0.85)
    s2 = res["study_2"]
    h = abs(proportion_effectsize(0.35, 0.20))
    n_ctrl_h = math.ceil(NormalIndPower().solve_power(effect_size=h, alpha=0.05, power=0.85, ratio=2.0))
    # Unpooled/pooled z-test gives n_ctrl ~ 118..131, n_treat ~ 2*n_ctrl
    nc, nt, ntot = int(s2["n_control"]), int(s2["n_treatment"]), int(s2["n_total"])
    assert abs(nc - n_ctrl_h) <= 15, f"n_control={nc} too far from exact ~{n_ctrl_h}"
    assert abs(nt - 2 * nc) <= 2, f"2:1 ratio violated: n_treatment={nt} vs 2*{nc}"
    assert ntot == nc + nt

    # Study 3: 3-arm ANOVA (f=0.25) + 3 Bonferroni pairwise comparisons (d=0.50, alpha/3 = 0.01667)
    s3 = res["study_3"]
    assert abs(float(s3["bonferroni_alpha"]) - (0.05 / 3.0)) <= 0.0005, f"Bad bonferroni_alpha: {s3['bonferroni_alpha']}"
    n_omni_total = FTestAnovaPower().solve_power(effect_size=0.25, alpha=0.05, power=0.80, k_groups=3)
    n_omni_grp = math.ceil(n_omni_total / 3.0)  # ~53/group
    n_pair_grp = math.ceil(TTestIndPower().solve_power(effect_size=0.50, alpha=0.05 / 3.0, power=0.80))  # ~86/group
    assert abs(int(s3["n_per_group_omnibus"]) - n_omni_grp) <= 4, f"Bad omnibus n/grp: {s3['n_per_group_omnibus']} vs ~{n_omni_grp}"
    assert abs(int(s3["n_per_group_pairwise_bonferroni"]) - n_pair_grp) <= 5, f"Bad pairwise bonf n/grp: {s3['n_per_group_pairwise_bonferroni']} vs ~{n_pair_grp}"
    assert int(s3["recommended_n_per_group"]) == max(int(s3["n_per_group_omnibus"]), int(s3["n_per_group_pairwise_bonferroni"]))
