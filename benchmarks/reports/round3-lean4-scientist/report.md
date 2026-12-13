# Real Lean 4 (v4.33.1) + Mathlib `@scientist` Workstation Benchmark Report

- **Toolchain:** Lean `v4.33.1` + Mathlib `v4.33.1` (trusted host kernel + `#print axioms` verification, zero web access)
- **Tasks (4):** `lean-1-pell-diophantine`, `lean-2-erdos-straus-reduction`, `lean-3-heron-quadratic-convergence`, `lean-4-schur-polynomial-primes` (`k=2` trials/arm)

## Summary by Arm

| Arm | Pass Rate (95% Wilson CI) | Infra | Total Billed $ | All-Attempts $/Pass | Avg Steps | Avg Kids | Cache Hit (Warm) | Avg Time |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| sol-direct | 8/8 (100.0%) [68-100%] | 0 | $1.107 | $0.138 | 11.4 | 0.00 | 83.2% (87.9%) | 77s |
| scientist-sol | 8/8 (100.0%) [68-100%] | 0 | $1.220 | $0.152 | 19.4 | 0.00 | 90.2% (92.9%) | 101s |
| sol-only-scientist-sol | 8/8 (100.0%) [68-100%] | 0 | $1.825 | $0.228 | 27.1 | 1.00 | 87.7% (90.1%) | 105s |
| scientist-neon | 8/8 (100.0%) [68-100%] | 0 | $2.153 | $0.269 | 8.6 | 0.00 | 73.9% (78.2%) | 112s |

## Per-Task Matrix (Passes / k)

| Task | sol-direct | scientist-sol | sol-only-scientist-sol | scientist-neon |
| --- | ---: | ---: | ---: | ---: |
| lean-1-pell-diophantine | 2/2 | 2/2 | 2/2 | 2/2 |
| lean-2-erdos-straus-reduction | 2/2 | 2/2 | 2/2 | 2/2 |
| lean-3-heron-quadratic-convergence | 2/2 | 2/2 | 2/2 | 2/2 |
| lean-4-schur-polynomial-primes | 2/2 | 2/2 | 2/2 | 2/2 |

## Per-Trial Outcomes

| Task | Arm | Rep | Outcome | Steps | Kids | Subagents | Cost ($) | Cache % | Time | Axioms / Note |
| --- | --- | ---: | --- | ---: | ---: | --- | ---: | ---: | ---: | --- |
| lean-1-pell-diophantine | scientist-neon | 1 | pass | 7 | 0 | — | $0.211 | 63.7% | 74s | propext, Classical.choice, Quot.sound |
| lean-1-pell-diophantine | scientist-neon | 2 | pass | 8 | 0 | — | $0.236 | 65.2% | 80s | propext, Classical.choice, Quot.sound |
| lean-1-pell-diophantine | scientist-sol | 1 | pass | 15 | 0 | — | $0.115 | 86.8% | 68s | propext, Classical.choice, Quot.sound |
| lean-1-pell-diophantine | scientist-sol | 2 | pass | 18 | 0 | — | $0.118 | 89.5% | 85s | propext, Classical.choice, Quot.sound |
| lean-1-pell-diophantine | sol-direct | 1 | pass | 9 | 0 | — | $0.117 | 78.4% | 65s | propext, Classical.choice, Quot.sound |
| lean-1-pell-diophantine | sol-direct | 2 | pass | 12 | 0 | — | $0.128 | 83.8% | 72s | propext, Classical.choice, Quot.sound |
| lean-1-pell-diophantine | sol-only-scientist-sol | 1 | pass | 21 | 1 | scientist:2 | $0.150 | 84.2% | 68s | propext, Classical.choice, Quot.sound |
| lean-1-pell-diophantine | sol-only-scientist-sol | 2 | pass | 21 | 1 | scientist:1 | $0.157 | 84.1% | 78s | propext, Classical.choice, Quot.sound |
| lean-2-erdos-straus-reduction | scientist-neon | 1 | pass | 10 | 0 | — | $0.385 | 73.9% | 158s | propext, Classical.choice, Quot.sound |
| lean-2-erdos-straus-reduction | scientist-neon | 2 | pass | 8 | 0 | — | $0.324 | 81.0% | 154s | propext, Classical.choice, Quot.sound |
| lean-2-erdos-straus-reduction | scientist-sol | 1 | pass | 23 | 0 | — | $0.173 | 91.7% | 141s | propext, Classical.choice, Quot.sound |
| lean-2-erdos-straus-reduction | scientist-sol | 2 | pass | 22 | 0 | — | $0.156 | 91.3% | 124s | propext, Classical.choice, Quot.sound |
| lean-2-erdos-straus-reduction | sol-direct | 1 | pass | 11 | 0 | — | $0.125 | 82.0% | 79s | propext, Classical.choice, Quot.sound |
| lean-2-erdos-straus-reduction | sol-direct | 2 | pass | 10 | 0 | — | $0.126 | 80.2% | 83s | propext, Classical.choice, Quot.sound |
| lean-2-erdos-straus-reduction | sol-only-scientist-sol | 1 | pass | 24 | 1 | scientist:1 | $0.227 | 86.0% | 106s | propext, Classical.choice, Quot.sound |
| lean-2-erdos-straus-reduction | sol-only-scientist-sol | 2 | pass | 34 | 1 | scientist:2 | $0.292 | 89.8% | 128s | propext, Classical.choice, Quot.sound |
| lean-3-heron-quadratic-convergence | scientist-neon | 1 | pass | 7 | 0 | — | $0.183 | 74.1% | 76s | propext, Classical.choice, Quot.sound |
| lean-3-heron-quadratic-convergence | scientist-neon | 2 | pass | 8 | 0 | — | $0.199 | 76.9% | 83s | propext, Classical.choice, Quot.sound |
| lean-3-heron-quadratic-convergence | scientist-sol | 1 | pass | 17 | 0 | — | $0.144 | 89.2% | 92s | propext, Classical.choice, Quot.sound |
| lean-3-heron-quadratic-convergence | scientist-sol | 2 | pass | 19 | 0 | — | $0.165 | 90.3% | 102s | propext, Classical.choice, Quot.sound |
| lean-3-heron-quadratic-convergence | sol-direct | 1 | pass | 13 | 0 | — | $0.143 | 85.9% | 74s | propext, Classical.choice, Quot.sound |
| lean-3-heron-quadratic-convergence | sol-direct | 2 | pass | 12 | 0 | — | $0.162 | 84.8% | 98s | propext, Classical.choice, Quot.sound |
| lean-3-heron-quadratic-convergence | sol-only-scientist-sol | 1 | pass | 32 | 1 | scientist:1 | $0.260 | 90.6% | 136s | propext, Classical.choice, Quot.sound |
| lean-3-heron-quadratic-convergence | sol-only-scientist-sol | 2 | pass | 29 | 1 | scientist:1 | $0.223 | 89.1% | 122s | propext, Classical.choice, Quot.sound |
| lean-4-schur-polynomial-primes | scientist-neon | 1 | pass | 12 | 0 | — | $0.341 | 79.6% | 146s | propext, Classical.choice, Quot.sound |
| lean-4-schur-polynomial-primes | scientist-neon | 2 | pass | 9 | 0 | — | $0.273 | 76.7% | 124s | propext, Classical.choice, Quot.sound |
| lean-4-schur-polynomial-primes | scientist-sol | 1 | pass | 20 | 0 | — | $0.168 | 90.2% | 91s | propext, Classical.choice, Quot.sound |
| lean-4-schur-polynomial-primes | scientist-sol | 2 | pass | 21 | 0 | — | $0.182 | 92.2% | 103s | propext, Classical.choice, Quot.sound |
| lean-4-schur-polynomial-primes | sol-direct | 1 | pass | 11 | 0 | — | $0.142 | 83.7% | 68s | propext, Classical.choice, Quot.sound |
| lean-4-schur-polynomial-primes | sol-direct | 2 | pass | 13 | 0 | — | $0.162 | 86.5% | 77s | propext, Classical.choice, Quot.sound |
| lean-4-schur-polynomial-primes | sol-only-scientist-sol | 1 | pass | 24 | 1 | scientist:1 | $0.203 | 87.6% | 106s | propext, Classical.choice, Quot.sound |
| lean-4-schur-polynomial-primes | sol-only-scientist-sol | 2 | pass | 32 | 1 | scientist:2 | $0.313 | 90.1% | 98s | propext, Classical.choice, Quot.sound |
