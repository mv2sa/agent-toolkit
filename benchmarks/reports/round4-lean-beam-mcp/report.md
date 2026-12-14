# Real Lean 4 (`v4.36.0`) + Mathlib `lean-beam-mcp` (`v0.2.0`) Benchmark Report

- **Model:** `github-copilot/gpt-6.2-sol#high` across all 4 arms (zero web access; hardened `CheckEnv.lean` `importModules(trustLevel := 0)` + `Meta.isDefEq` + `Lean.collectAxioms` verification)
- **Standing MCP Token Isolation on `build` (cold Step 1):** `no_mcp = 10,150` | `unisolated legacy (24 tools) = 14,243 (+4,093)` | **`codemode = 10,315 (+165, -96%)`** | **`isolated on @scientist = 10,150 (+0)`**
- **Tasks (4):** `beam-1-multifile-repair`, `beam-2-large-calculus-holes`, `beam-3-imo1988-q6-vieta-jumping`, `beam-4-imo2019-p1-functional-eq` (`k=2` trials/arm)

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Avg Beam Calls | Avg Shell | Cache (Warm) | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| sol-direct | 8/8 (100.0%) [68-100%] | 0 | $0.964 | $0.120 | 11.1 | 0.00 | 0.0 | 7.8 | 81.0% (87.0%) | 68s |
| sol-beam-codemode | 8/8 (100.0%) [68-100%] | 0 | $1.003 | $0.125 | 11.6 | 0.00 | 2.9 | 7.5 | 81.4% (87.1%) | 74s |
| scientist-beam-mcp | 8/8 (100.0%) [68-100%] | 0 | $1.001 | $0.125 | 12.4 | 0.00 | 4.5 | 3.5 | 82.0% (88.2%) | 67s |
| sol-delegated-beam-mcp | 8/8 (100.0%) [68-100%] | 0 | $1.694 | $0.212 | 27.0 | 1.00 | 5.1 | 14.5 | 87.4% (89.8%) | 106s |

## Per-Task Matrix (Passes / k)

| Task | sol-direct | sol-beam-codemode | scientist-beam-mcp | sol-delegated-beam-mcp |
| --- | ---: | ---: | ---: | ---: |
| beam-1-multifile-repair | 2/2 | 2/2 | 2/2 | 2/2 |
| beam-2-large-calculus-holes | 2/2 | 2/2 | 2/2 | 2/2 |
| beam-3-imo1988-q6-vieta-jumping | 2/2 | 2/2 | 2/2 | 2/2 |
| beam-4-imo2019-p1-functional-eq | 2/2 | 2/2 | 2/2 | 2/2 |

## Per-Trial Outcomes

| Task | Arm | Rep | Outcome | Steps | Kids | Beam Calls | Shell | Cost ($) | Cache % | Time | Note |
| --- | --- | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| beam-1-multifile-repair | scientist-beam-mcp | 1 | pass | 22 | 0 | 8 | 7 | $0.190 | 91.5% | 115s | propext, Classical.choice, Quot.sound |
| beam-1-multifile-repair | scientist-beam-mcp | 2 | pass | 18 | 0 | 7 | 5 | $0.153 | 88.9% | 86s | propext, Classical.choice, Quot.sound |
| beam-1-multifile-repair | sol-beam-codemode | 1 | pass | 21 | 0 | 6 | 7 | $0.206 | 91.4% | 143s | propext, Classical.choice, Quot.sound |
| beam-1-multifile-repair | sol-beam-codemode | 2 | pass | 15 | 0 | 4 | 12 | $0.155 | 87.4% | 99s | propext, Classical.choice, Quot.sound |
| beam-1-multifile-repair | sol-delegated-beam-mcp | 1 | pass | 28 | 1 | 7 | 11 | $0.229 | 89.1% | 123s | propext, Classical.choice, Quot.sound |
| beam-1-multifile-repair | sol-delegated-beam-mcp | 2 | pass | 36 | 1 | 5 | 21 | $0.301 | 91.0% | 141s | propext, Classical.choice, Quot.sound |
| beam-1-multifile-repair | sol-direct | 1 | pass | 21 | 0 | 0 | 15 | $0.224 | 91.8% | 145s | propext, Classical.choice, Quot.sound |
| beam-1-multifile-repair | sol-direct | 2 | pass | 14 | 0 | 0 | 10 | $0.154 | 86.9% | 79s | propext, Classical.choice, Quot.sound |
| beam-2-large-calculus-holes | scientist-beam-mcp | 1 | pass | 8 | 0 | 3 | 1 | $0.103 | 75.7% | 48s | propext, Classical.choice, Quot.sound |
| beam-2-large-calculus-holes | scientist-beam-mcp | 2 | pass | 7 | 0 | 4 | 2 | $0.103 | 73.1% | 45s | propext, Classical.choice, Quot.sound |
| beam-2-large-calculus-holes | sol-beam-codemode | 1 | pass | 6 | 0 | 0 | 4 | $0.083 | 68.6% | 34s | propext, Classical.choice, Quot.sound |
| beam-2-large-calculus-holes | sol-beam-codemode | 2 | pass | 9 | 0 | 3 | 5 | $0.105 | 79.4% | 48s | propext, Classical.choice, Quot.sound |
| beam-2-large-calculus-holes | sol-delegated-beam-mcp | 1 | pass | 20 | 1 | 3 | 12 | $0.187 | 84.1% | 64s | propext, Classical.choice, Quot.sound |
| beam-2-large-calculus-holes | sol-delegated-beam-mcp | 2 | pass | 16 | 1 | 3 | 8 | $0.157 | 80.4% | 55s | propext, Classical.choice, Quot.sound |
| beam-2-large-calculus-holes | sol-direct | 1 | pass | 7 | 0 | 0 | 6 | $0.088 | 73.2% | 42s | propext, Classical.choice, Quot.sound |
| beam-2-large-calculus-holes | sol-direct | 2 | pass | 8 | 0 | 0 | 5 | $0.087 | 77.0% | 38s | propext, Classical.choice, Quot.sound |
| beam-3-imo1988-q6-vieta-jumping | scientist-beam-mcp | 1 | pass | 9 | 0 | 3 | 2 | $0.115 | 78.7% | 62s | propext, Classical.choice, Quot.sound |
| beam-3-imo1988-q6-vieta-jumping | scientist-beam-mcp | 2 | pass | 9 | 0 | 3 | 3 | $0.110 | 78.7% | 63s | propext, Classical.choice, Quot.sound |
| beam-3-imo1988-q6-vieta-jumping | sol-beam-codemode | 1 | pass | 13 | 0 | 4 | 8 | $0.137 | 86.1% | 90s | propext, Classical.choice, Quot.sound |
| beam-3-imo1988-q6-vieta-jumping | sol-beam-codemode | 2 | pass | 8 | 0 | 0 | 5 | $0.093 | 75.1% | 52s | propext, Classical.choice, Quot.sound |
| beam-3-imo1988-q6-vieta-jumping | sol-delegated-beam-mcp | 1 | pass | 28 | 1 | 4 | 17 | $0.206 | 88.8% | 87s | propext, Classical.choice, Quot.sound |
| beam-3-imo1988-q6-vieta-jumping | sol-delegated-beam-mcp | 2 | pass | 22 | 1 | 4 | 11 | $0.177 | 86.1% | 86s | propext, Classical.choice, Quot.sound |
| beam-3-imo1988-q6-vieta-jumping | sol-direct | 1 | pass | 9 | 0 | 0 | 7 | $0.092 | 78.4% | 54s | propext, Classical.choice, Quot.sound |
| beam-3-imo1988-q6-vieta-jumping | sol-direct | 2 | pass | 9 | 0 | 0 | 7 | $0.106 | 78.4% | 63s | propext, Classical.choice, Quot.sound |
| beam-4-imo2019-p1-functional-eq | scientist-beam-mcp | 1 | pass | 14 | 0 | 4 | 5 | $0.115 | 85.6% | 63s | propext, Classical.choice, Quot.sound |
| beam-4-imo2019-p1-functional-eq | scientist-beam-mcp | 2 | pass | 12 | 0 | 4 | 3 | $0.112 | 83.5% | 57s | propext, Classical.choice, Quot.sound |
| beam-4-imo2019-p1-functional-eq | sol-beam-codemode | 1 | pass | 11 | 0 | 3 | 11 | $0.109 | 81.9% | 62s | propext, Classical.choice, Quot.sound |
| beam-4-imo2019-p1-functional-eq | sol-beam-codemode | 2 | pass | 10 | 0 | 3 | 8 | $0.114 | 81.0% | 65s | propext, Classical.choice, Quot.sound |
| beam-4-imo2019-p1-functional-eq | sol-delegated-beam-mcp | 1 | pass | 41 | 1 | 9 | 22 | $0.235 | 92.2% | 204s | propext, Classical.choice, Quot.sound |
| beam-4-imo2019-p1-functional-eq | sol-delegated-beam-mcp | 2 | pass | 25 | 1 | 6 | 14 | $0.202 | 87.3% | 87s | propext, Classical.choice, Quot.sound |
| beam-4-imo2019-p1-functional-eq | sol-direct | 1 | pass | 12 | 0 | 0 | 6 | $0.119 | 83.9% | 69s | propext, Classical.choice, Quot.sound |
| beam-4-imo2019-p1-functional-eq | sol-direct | 2 | pass | 9 | 0 | 0 | 6 | $0.094 | 78.5% | 53s | propext, Classical.choice, Quot.sound |
