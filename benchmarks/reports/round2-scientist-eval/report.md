# Agent-Toolkit Benchmark Report

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| scientist-standalone | 6/6 (100.0%) [61-100%] | 0 | $1.373 | $0.229 | 12.5 | 1.00 | 84.6% (89.8%) | 0 | 61s |
| sol-direct | 4/6 (66.7%) [30-90%] | 0 | $0.306 | $0.076 | 9.3 | 0.00 | 93.5% (92.7%) | 0 | 53s |
| sol-only-scientist | 5/6 (83.3%) [44-97%] | 0 | $0.984 | $0.197 | 15.0 | 1.00 | 87.2% (87.1%) | 0 | 62s |
| sol-only-scientist-sol | 4/6 (66.7%) [30-90%] | 0 | $0.601 | $0.150 | 16.8 | 1.00 | 90.4% (90.0%) | 0 | 62s |

## Per-Trial Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Skills | Cost ($) | Cache % | Time |
| --- | --- | --- | ---: | ---: | --- | --- | ---: | ---: | ---: |
| sci-1-lefttosolve-bio-certified | scientist-standalone | pass | 15 | 1 | scientist:2 | — | $0.281 | 81.0% | 67s |
| sci-1-lefttosolve-bio-certified | scientist-standalone | pass | 17 | 1 | scientist:2 | — | $0.253 | 91.0% | 81s |
| sci-1-lefttosolve-bio-certified | sol-direct | fail | 10 | 0 | scientist:1 | — | $0.066 | 93.6% | 67s |
| sci-1-lefttosolve-bio-certified | sol-direct | fail | 9 | 0 | scientist:1 | — | $0.058 | 93.3% | 61s |
| sci-1-lefttosolve-bio-certified | sol-only-scientist | pass | 13 | 1 | scientist:1 | — | $0.164 | 76.2% | 57s |
| sci-1-lefttosolve-bio-certified | sol-only-scientist | fail | 15 | 1 | scientist:1 | — | $0.150 | 89.6% | 62s |
| sci-1-lefttosolve-bio-certified | sol-only-scientist-sol | fail | 17 | 1 | scientist:2 | — | $0.104 | 84.7% | 56s |
| sci-1-lefttosolve-bio-certified | sol-only-scientist-sol | fail | 13 | 1 | scientist:1 | — | $0.065 | 93.9% | 51s |
| sci-2-lefttosolve-math-loopholes | scientist-standalone | pass | 15 | 1 | scientist:1 | — | $0.231 | 89.3% | 54s |
| sci-2-lefttosolve-math-loopholes | scientist-standalone | pass | 11 | 1 | scientist:1 | — | $0.181 | 85.7% | 46s |
| sci-2-lefttosolve-math-loopholes | sol-direct | pass | 9 | 0 | scientist:1 | — | $0.043 | 93.7% | 48s |
| sci-2-lefttosolve-math-loopholes | sol-direct | pass | 14 | 0 | other_agent:1, scientist:1 | — | $0.060 | 94.6% | 57s |
| sci-2-lefttosolve-math-loopholes | sol-only-scientist | pass | 18 | 1 | scientist:1 | — | $0.165 | 90.7% | 65s |
| sci-2-lefttosolve-math-loopholes | sol-only-scientist | pass | 15 | 1 | scientist:1 | — | $0.160 | 88.0% | 51s |
| sci-2-lefttosolve-math-loopholes | sol-only-scientist-sol | pass | 14 | 1 | scientist:1 | — | $0.087 | 88.8% | 46s |
| sci-2-lefttosolve-math-loopholes | sol-only-scientist-sol | pass | 25 | 1 | scientist:1 | — | $0.164 | 90.7% | 99s |
| sci-3-rare-disease-budget | scientist-standalone | pass | 8 | 1 | scientist:1 | — | $0.181 | 82.8% | 56s |
| sci-3-rare-disease-budget | scientist-standalone | pass | 9 | 1 | scientist:1 | — | $0.246 | 71.4% | 60s |
| sci-3-rare-disease-budget | sol-direct | pass | 7 | 0 | scientist:1 | — | $0.038 | 92.0% | 41s |
| sci-3-rare-disease-budget | sol-direct | pass | 7 | 0 | scientist:1 | — | $0.042 | 92.0% | 43s |
| sci-3-rare-disease-budget | sol-only-scientist | pass | 15 | 1 | scientist:2 | — | $0.175 | 88.2% | 71s |
| sci-3-rare-disease-budget | sol-only-scientist | pass | 14 | 1 | scientist:1 | — | $0.170 | 87.6% | 68s |
| sci-3-rare-disease-budget | sol-only-scientist-sol | pass | 14 | 1 | scientist:1 | — | $0.083 | 91.2% | 48s |
| sci-3-rare-disease-budget | sol-only-scientist-sol | pass | 18 | 1 | scientist:2 | — | $0.098 | 93.2% | 74s |
