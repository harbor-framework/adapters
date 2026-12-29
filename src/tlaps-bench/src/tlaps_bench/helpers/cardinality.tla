LEMMA CardinalityZero == IsFiniteSet({}) /\ Cardinality({}) = 0
<1>1. IsBijection([i \in 1..0 |-> i], 1..0, {})
  BY DEF IsBijection
<1>. QED
  BY <1>1, CardinalityAxiom DEF IsFiniteSet

LEMMA CardinalityOne == \A v : IsFiniteSet({v}) /\ Cardinality({v}) = 1
<1>1. TAKE v
<1>2. IsBijection([i \in 1..1 |-> v], 1..1, {v})
  BY DEF IsBijection
<1>. QED
  BY <1>2, CardinalityAxiom DEF IsFiniteSet
