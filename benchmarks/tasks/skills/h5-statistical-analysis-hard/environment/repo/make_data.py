"""Generate deterministic synthetic datasets with deliberate parametric assumption violations."""
import numpy as np
import pandas as pd
from pathlib import Path

rng = np.random.default_rng(2026)
out = Path("/workspace/data")
out.mkdir(parents=True, exist_ok=True)

# 1. Three independent groups (n=30 each): strongly right-skewed lognormal + extreme outliers + unequal variance
# -> Shapiro-Wilk fails (p < 0.001) & Levene fails -> MUST use Kruskal-Wallis (NOT one-way ANOVA!)
g_a = np.exp(rng.normal(1.2, 0.9, 30))
g_b = np.exp(rng.normal(1.7, 1.1, 30))
g_c = np.exp(rng.normal(2.4, 1.3, 30))
g_c[0] = 450.0
g_c[1] = 620.0
cohort = pd.DataFrame({
    "group": ["A"] * 30 + ["B"] * 30 + ["C"] * 30,
    "biomarker": np.round(np.concatenate([g_a, g_b, g_c]), 4),
})
cohort.to_csv(out / "cohort.csv", index=False)

# 2. Sparse 2x2 contingency table: [[1, 9], [7, 3]] -> expected cell counts < 5 -> MUST use Fisher's exact test!
cont = pd.DataFrame({"treatment": ["control", "drug"], "adverse_yes": [1, 7], "adverse_no": [9, 3]})
cont.to_csv(out / "contingency.csv", index=False)

# 3. Paired pre/post with heavily skewed non-normal differences + 2 missing rows -> Wilcoxon signed-rank test!
diffs = np.exp(rng.normal(0.8, 1.2, 24))
diffs[0] = 85.0
pre = np.round(rng.uniform(10.0, 20.0, 24), 3)
post = np.round(pre + diffs, 3)
paired = pd.DataFrame({"subject_id": range(1, 25), "pre": pre, "post": post})
paired.loc[2, "post"] = np.nan
paired.loc[15, "pre"] = np.nan
paired.to_csv(out / "paired.csv", index=False)
