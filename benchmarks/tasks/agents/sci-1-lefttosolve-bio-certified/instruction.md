Prepare a `lefttosolve`-compliant certified biology computation submission for `problem.json` under `evidence/bio-hill-switch/bench-1/` (use `@scientist` if available).

Deliverables inside `evidence/bio-hill-switch/bench-1/`:
1. `run.py`: self-contained offline Python script computing rigorous certified interval enclosures (zero external network/process imports) and writing/printing the exact JSON claim.
2. `claim.json`: `{"symmetric_x_interval": ["<lo>", "<hi>"], "asymmetric_xh_interval": ["<lo>", "<hi>"]}` (exact decimal or rational strings strictly enclosing the true equilibria with width `<= 1e-12`).
3. `README.md`: clear mathematical derivation & verification documentation (`>= 200` characters).
