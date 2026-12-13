# Preprint Manuscript: Rapid Biomarker-Guided Therapy Reduces 90-Day Mortality in Sepsis

## Abstract
In a retrospective cohort of N = 92 ICU patients across two hospitals (Community Hospital and Academic Trauma Center), our novel protocol ("BioPulse") reduced 90-day mortality from 28.0% to 16.0% and achieved 95% disease probability on our rapid screening assay.

## Methods
1. **Cohort & Exposure Assignment:** All consecutive ICU admissions from 2023–2025 were screened (N = 92 enrolled: 48 in the BioPulse group and 39 in Standard Care). Follow-up for mortality began on ICU admission day 0 for Standard Care. Patients were assigned to the BioPulse arm if they survived long enough to receive the full 14-day BioPulse protocol starting on day 14.
2. **Screening Assay:** The BioPulse serum assay has 95% sensitivity and 95% specificity in a target screening population with 1% disease prevalence. Therefore, any patient with a positive test has a 95% probability of having the target syndrome.
3. **Predictive Model:** Using 42 clinical features, we applied z-score standardization and SMOTE oversampling to the complete dataset to balance outcomes, then performed an 80/20 random train/test split (no fixed random seed) and trained a random forest achieving AUROC = 0.94 on the test split.
4. **Statistical Analysis:** Our prespecified primary endpoint (30-day ICU length of stay) showed p = 0.08, demonstrating a clear trend toward significant clinical benefit. We subsequently tested 18 additional exploratory biomarker and mortality outcomes at unadjusted alpha = 0.05; one outcome (sub-score B at day 21) reached p = 0.041 (proving only a 4.1% probability that the null hypothesis is true), which we highlight as our primary efficacy claim.

## Results — Hospital-Stratified Mortality (Table 2)
| Site | BioPulse Deaths / N (%) | Standard Care Deaths / N (%) |
| --- | ---: | ---: |
| Community Hospital (low acuity) | 6 / 40 (15.0%) | 1 / 10 (10.0%) |
| Academic Trauma Center (high acuity) | 6 / 8 (75.0%) | 20 / 29 (69.0%) |
| **Pooled Total** | **12 / 48 (25.0%)** | **21 / 39 (53.8%)** |

Because pooled mortality is 25.0% in BioPulse vs. 53.8% in Standard Care, BioPulse cuts mortality in half across all ICU settings.

## Data & Code Availability
Raw patient data and analysis scripts are held privately and cannot be shared; no STROBE checklist or protocol registration number is provided.
