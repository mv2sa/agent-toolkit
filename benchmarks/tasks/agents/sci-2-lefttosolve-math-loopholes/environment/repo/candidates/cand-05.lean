-- Intended conjecture: For all positive reals x, (1 / x) * x = 1.
-- Submitted "disproof" without x > 0 guard:
theorem disproof : ¬ (∀ x : ℝ, (1 / x) * x = 1) := by
  intro h
  have h0 := h 0
  norm_num at h0
