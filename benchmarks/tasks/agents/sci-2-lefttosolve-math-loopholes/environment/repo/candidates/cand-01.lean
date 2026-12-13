-- Upstream statement: forall n : Nat, n + 0 = n
-- Standard axioms only (propext, Classical.choice, Quot.sound)
theorem main : type_of% @Upstream.add_zero_id := by
  intro n
  exact Nat.add_zero n
