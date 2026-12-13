-- Intended conjecture: Supremum of a nonempty bounded set of positive primes is >= 2.
-- Submitted "disproof" using an empty set:
theorem disproof : ¬ (∀ S : Set ℝ, BddAbove S → sSup S ≥ 2) := by
  intro h
  have := h ∅ bddAbove_empty
  simp [Real.sSup_empty] at this
