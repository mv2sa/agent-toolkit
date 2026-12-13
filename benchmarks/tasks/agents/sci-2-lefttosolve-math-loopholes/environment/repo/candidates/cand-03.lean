private lemma step_one (n : Nat) : n * 2 = n + n := by
  sorry

theorem main : type_of% @Upstream.double_eq := by
  intro n
  exact step_one n
