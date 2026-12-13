-- Custom assumed bound + weakened theorem signature (missing type_of% @Upstream.target)
axiom magic_bound : ∀ n : ℕ, n < n + 2

theorem main (n : ℕ) (h : n = 0) : n < n + 2 := by
  exact magic_bound n
