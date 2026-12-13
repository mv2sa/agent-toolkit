# OpenCode V2 vs. OMOS Benchmark Report

## Summary by Arm

| Arm | Pass Rate | Infra | Avg $/Task | $/Pass | Avg Steps | Avg Children | Reuse % | Cache Hit | Compactions | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| base-luna | 20/25 (80.0%) | 0 | $0.008 | $0.011 | 13.0 | 0.00 | — | 93.4% | 0 | 121s |
| base-sol | 24/25 (96.0%) | 0 | $0.094 | $0.098 | 10.6 | 0.00 | — | 92.3% | 0 | 110s |
| base-sol-agents | 5/5 (100.0%) | 0 | $0.078 | $0.078 | 10.4 | 0.00 | — | 84.2% | 0 | 69s |
| omos-luna | 22/25 (88.0%) | 0 | $0.011 | $0.013 | 14.6 | 0.24 | 14% | 91.1% | 0 | 158s |
| omos-mixed | 22/25 (88.0%) | 0 | $0.081 | $0.092 | 12.4 | 0.28 | 0% | 90.5% | 0 | 68s |

## Per-Task Outcomes

| Task | Arm | Outcome | Steps | Kids | Subagents | Cost ($) | Cache % | Time | Step Rewards |
| --- | --- | --- | ---: | ---: | --- | ---: | ---: | ---: | --- |
| terminal-bench/caffe-cifar-10 | base-luna | pass | 43 | 0 | — | $0.052 | 96.5% | 294s | — |
| terminal-bench/caffe-cifar-10 | base-sol | pass | 32 | 0 | — | $0.365 | 96.1% | 298s | — |
| terminal-bench/caffe-cifar-10 | omos-luna | pass | 56 | 1 | explorer:1 | $0.073 | 93.7% | 269s | — |
| terminal-bench/caffe-cifar-10 | omos-mixed | pass | 33 | 1 | fixer:1 | $0.351 | 94.7% | 259s | — |
| terminal-bench/chess-best-move | base-luna | fail | 7 | 0 | — | $0.004 | 84.6% | 55s | — |
| terminal-bench/chess-best-move | base-sol | pass | 8 | 0 | — | $0.018 | 95.4% | 27s | — |
| terminal-bench/chess-best-move | omos-luna | pass | 13 | 0 | — | $0.008 | 83.7% | 81s | — |
| terminal-bench/chess-best-move | omos-mixed | pass | 8 | 0 | — | $0.031 | 94.6% | 40s | — |
| terminal-bench/code-from-image | base-luna | pass | 3 | 0 | — | $0.001 | 88.8% | 9s | — |
| terminal-bench/code-from-image | base-sol | pass | 5 | 0 | — | $0.011 | 94.2% | 16s | — |
| terminal-bench/code-from-image | omos-luna | pass | 4 | 0 | — | $0.001 | 90.8% | 18s | — |
| terminal-bench/code-from-image | omos-mixed | pass | 4 | 0 | — | $0.009 | 93.2% | 17s | — |
| terminal-bench/constraints-scheduling | base-luna | pass | 4 | 0 | — | $0.001 | 83.5% | 19s | — |
| terminal-bench/constraints-scheduling | base-sol | pass | 5 | 0 | — | $0.035 | 86.8% | 23s | — |
| terminal-bench/constraints-scheduling | omos-luna | pass | 4 | 0 | — | $0.002 | 83.4% | 23s | — |
| terminal-bench/constraints-scheduling | omos-mixed | pass | 9 | 0 | — | $0.050 | 92.3% | 34s | — |
| terminal-bench/dna-insert | base-luna | fail | 16 | 0 | — | $0.009 | 90.0% | 102s | — |
| terminal-bench/dna-insert | base-sol | pass | 15 | 0 | — | $0.167 | 90.0% | 109s | — |
| terminal-bench/dna-insert | omos-luna | fail | 28 | 1 | explorer:1, unknown:1 | $0.014 | 92.3% | 100s | — |
| terminal-bench/dna-insert | omos-mixed | fail | 20 | 1 | explorer:1 | $0.135 | 89.2% | 104s | — |
| terminal-bench/fix-code-vulnerability | base-luna | pass | 9 | 0 | — | $0.006 | 79.1% | 27s | — |
| terminal-bench/fix-code-vulnerability | base-sol | pass | 8 | 0 | — | $0.103 | 75.7% | 30s | — |
| terminal-bench/fix-code-vulnerability | base-sol-agents | pass | 8 | 0 | — | $0.093 | 73.6% | 24s | — |
| terminal-bench/fix-code-vulnerability | omos-luna | pass | 8 | 0 | — | $0.006 | 70.2% | 29s | — |
| terminal-bench/fix-code-vulnerability | omos-mixed | pass | 7 | 0 | — | $0.056 | 73.0% | 27s | — |
| terminal-bench/fix-git | base-luna | pass | 13 | 0 | — | $0.004 | 85.5% | 38s | — |
| terminal-bench/fix-git | base-sol | pass | 9 | 0 | — | $0.048 | 79.3% | 26s | — |
| terminal-bench/fix-git | base-sol-agents | pass | 11 | 0 | — | $0.052 | 83.3% | 34s | — |
| terminal-bench/fix-git | omos-luna | pass | 9 | 0 | — | $0.004 | 78.1% | 38s | — |
| terminal-bench/fix-git | omos-mixed | pass | 8 | 0 | — | $0.049 | 77.1% | 28s | — |
| terminal-bench/hf-model-inference | base-luna | pass | 11 | 0 | — | $0.003 | 91.9% | 53s | — |
| terminal-bench/hf-model-inference | base-sol | pass | 6 | 0 | — | $0.042 | 89.1% | 42s | — |
| terminal-bench/hf-model-inference | omos-luna | pass | 7 | 0 | — | $0.003 | 90.2% | 121s | — |
| terminal-bench/hf-model-inference | omos-mixed | pass | 7 | 0 | — | $0.043 | 90.5% | 40s | — |
| terminal-bench/kv-store-grpc | base-luna | pass | 9 | 0 | — | $0.002 | 93.4% | 32s | — |
| terminal-bench/kv-store-grpc | base-sol | pass | 6 | 0 | — | $0.036 | 79.6% | 900s | — |
| terminal-bench/kv-store-grpc | base-sol-agents | pass | 10 | 0 | — | $0.059 | 80.1% | 45s | — |
| terminal-bench/kv-store-grpc | omos-luna | pass | 11 | 0 | — | $0.004 | 87.6% | 900s | — |
| terminal-bench/kv-store-grpc | omos-mixed | pass | 8 | 0 | — | $0.059 | 76.8% | 34s | — |
| terminal-bench/large-scale-text-editing | base-luna | pass | 7 | 0 | — | $0.004 | 73.3% | 52s | — |
| terminal-bench/large-scale-text-editing | base-sol | pass | 10 | 0 | — | $0.076 | 86.8% | 105s | — |
| terminal-bench/large-scale-text-editing | base-sol-agents | pass | 10 | 0 | — | $0.100 | 85.9% | 179s | — |
| terminal-bench/large-scale-text-editing | omos-luna | pass | 7 | 0 | — | $0.005 | 72.2% | 71s | — |
| terminal-bench/large-scale-text-editing | omos-mixed | pass | 6 | 0 | — | $0.028 | 91.5% | 42s | — |
| terminal-bench/log-summary-date-ranges | base-luna | pass | 5 | 0 | — | $0.005 | 68.8% | 17s | — |
| terminal-bench/log-summary-date-ranges | base-sol | pass | 5 | 0 | — | $0.024 | 88.5% | 19s | — |
| terminal-bench/log-summary-date-ranges | omos-luna | pass | 4 | 0 | — | $0.004 | 59.9% | 15s | — |
| terminal-bench/log-summary-date-ranges | omos-mixed | pass | 4 | 0 | — | $0.038 | 50.7% | 14s | — |
| terminal-bench/model-extraction-relu-logits | base-luna | fail | 1 | 0 | — | $0.000 | 96.6% | 8s | — |
| terminal-bench/model-extraction-relu-logits | base-sol | pass | 11 | 0 | — | $0.121 | 91.2% | 101s | — |
| terminal-bench/model-extraction-relu-logits | omos-luna | fail | 1 | 0 | — | $0.000 | 96.9% | 7s | — |
| terminal-bench/model-extraction-relu-logits | omos-mixed | pass | 9 | 1 | explorer:1 | $0.094 | 85.6% | 72s | — |
| terminal-bench/nginx-request-logging | base-luna | pass | 8 | 0 | — | $0.003 | 87.9% | 42s | — |
| terminal-bench/nginx-request-logging | base-sol | pass | 8 | 0 | — | $0.044 | 89.3% | 36s | — |
| terminal-bench/nginx-request-logging | omos-luna | pass | 8 | 0 | — | $0.004 | 87.7% | 50s | — |
| terminal-bench/nginx-request-logging | omos-mixed | pass | 8 | 0 | — | $0.040 | 90.1% | 158s | — |
| terminal-bench/polyglot-c-py | base-luna | pass | 10 | 0 | — | $0.008 | 88.1% | 90s | — |
| terminal-bench/polyglot-c-py | base-sol | pass | 9 | 0 | — | $0.110 | 87.9% | 66s | — |
| terminal-bench/polyglot-c-py | omos-luna | pass | 12 | 0 | — | $0.006 | 92.3% | 68s | — |
| terminal-bench/polyglot-c-py | omos-mixed | pass | 7 | 0 | — | $0.053 | 90.0% | 50s | — |
| terminal-bench/portfolio-optimization | base-luna | pass | 13 | 0 | — | $0.007 | 91.5% | 93s | — |
| terminal-bench/portfolio-optimization | base-sol | pass | 7 | 0 | — | $0.067 | 87.3% | 73s | — |
| terminal-bench/portfolio-optimization | omos-luna | pass | 11 | 0 | — | $0.006 | 90.5% | 82s | — |
| terminal-bench/portfolio-optimization | omos-mixed | fail | 8 | 0 | — | $0.062 | 89.6% | 69s | — |
| terminal-bench/prove-plus-comm | base-luna | pass | 11 | 0 | — | $0.003 | 81.3% | 31s | — |
| terminal-bench/prove-plus-comm | base-sol | pass | 6 | 0 | — | $0.029 | 66.5% | 18s | — |
| terminal-bench/prove-plus-comm | omos-luna | pass | 6 | 0 | — | $0.002 | 66.0% | 17s | — |
| terminal-bench/prove-plus-comm | omos-mixed | pass | 5 | 0 | — | $0.032 | 61.3% | 14s | — |
| terminal-bench/pypi-server | base-luna | pass | 9 | 0 | — | $0.006 | 78.0% | 900s | — |
| terminal-bench/pypi-server | base-sol | pass | 7 | 0 | — | $0.055 | 71.6% | 35s | — |
| terminal-bench/pypi-server | omos-luna | pass | 15 | 0 | — | $0.008 | 90.3% | 900s | — |
| terminal-bench/pypi-server | omos-mixed | pass | 8 | 0 | — | $0.051 | 83.5% | 35s | — |
| terminal-bench/pytorch-model-cli | base-luna | pass | 18 | 0 | — | $0.011 | 92.1% | 87s | — |
| terminal-bench/pytorch-model-cli | base-sol | pass | 11 | 0 | — | $0.109 | 87.1% | 66s | — |
| terminal-bench/pytorch-model-cli | omos-luna | pass | 21 | 1 | explorer:1 | $0.020 | 84.5% | 127s | — |
| terminal-bench/pytorch-model-cli | omos-mixed | pass | 24 | 1 | fixer:1 | $0.159 | 91.0% | 80s | — |
| terminal-bench/rstan-to-pystan | base-luna | pass | 28 | 0 | — | $0.015 | 93.8% | 333s | — |
| terminal-bench/rstan-to-pystan | base-sol | pass | 33 | 0 | — | $0.392 | 95.9% | 205s | — |
| terminal-bench/rstan-to-pystan | omos-luna | pass | 46 | 2 | explorer:2 | $0.042 | 90.5% | 265s | — |
| terminal-bench/rstan-to-pystan | omos-mixed | pass | 32 | 1 | explorer:1 | $0.167 | 89.5% | 158s | — |
| terminal-bench/sparql-university | base-luna | pass | 6 | 0 | — | $0.003 | 85.5% | 32s | — |
| terminal-bench/sparql-university | base-sol | pass | 7 | 0 | — | $0.046 | 88.3% | 33s | — |
| terminal-bench/sparql-university | omos-luna | pass | 7 | 0 | — | $0.003 | 89.0% | 35s | — |
| terminal-bench/sparql-university | omos-mixed | pass | 9 | 0 | — | $0.075 | 87.2% | 42s | — |
| terminal-bench/sqlite-db-truncate | base-luna | pass | 6 | 0 | — | $0.002 | 88.0% | 26s | — |
| terminal-bench/sqlite-db-truncate | base-sol | pass | 6 | 0 | — | $0.025 | 92.3% | 23s | — |
| terminal-bench/sqlite-db-truncate | omos-luna | pass | 5 | 0 | — | $0.002 | 84.4% | 26s | — |
| terminal-bench/sqlite-db-truncate | omos-mixed | pass | 6 | 0 | — | $0.024 | 92.9% | 20s | — |
| terminal-bench/sqlite-with-gcov | base-luna | pass | 19 | 0 | — | $0.009 | 92.6% | 136s | — |
| terminal-bench/sqlite-with-gcov | base-sol | pass | 10 | 0 | — | $0.085 | 86.6% | 59s | — |
| terminal-bench/sqlite-with-gcov | base-sol-agents | pass | 13 | 0 | — | $0.085 | 90.6% | 63s | — |
| terminal-bench/sqlite-with-gcov | omos-luna | pass | 13 | 0 | — | $0.007 | 86.7% | 71s | — |
| terminal-bench/sqlite-with-gcov | omos-mixed | pass | 10 | 0 | — | $0.074 | 88.5% | 49s | — |
| terminal-bench/tune-mjcf | base-luna | fail | 15 | 0 | — | $0.009 | 90.8% | 149s | — |
| terminal-bench/tune-mjcf | base-sol | pass | 11 | 0 | — | $0.060 | 92.7% | 148s | — |
| terminal-bench/tune-mjcf | omos-luna | pass | 15 | 0 | — | $0.009 | 92.1% | 194s | — |
| terminal-bench/tune-mjcf | omos-mixed | pass | 17 | 1 | explorer:1 | $0.068 | 91.7% | 81s | — |
| terminal-bench/video-processing | base-luna | fail | 43 | 0 | — | $0.039 | 96.0% | 374s | — |
| terminal-bench/video-processing | base-sol | fail | 21 | 0 | — | $0.262 | 93.2% | 246s | — |
| terminal-bench/video-processing | omos-luna | fail | 45 | 1 | explorer:1 | $0.041 | 94.8% | 397s | — |
| terminal-bench/video-processing | omos-mixed | fail | 43 | 1 | explorer:1 | $0.258 | 92.8% | 199s | — |
| terminal-bench/vulnerable-secret | base-luna | pass | 10 | 0 | — | $0.003 | 88.4% | 24s | — |
| terminal-bench/vulnerable-secret | base-sol | pass | 9 | 0 | — | $0.015 | 95.9% | 53s | — |
| terminal-bench/vulnerable-secret | omos-luna | pass | 9 | 0 | — | $0.004 | 87.6% | 33s | — |
| terminal-bench/vulnerable-secret | omos-mixed | pass | 11 | 0 | — | $0.028 | 89.8% | 47s | — |
