LEMMA Invariant == Spec => []TypeOK
<1>1. Init => TypeOK
  BY SMTT("r30") DEF Init, InitState, TypeOK, State
<1>2. TypeOK /\ [Next]_state => TypeOK'
  BY SMTT("r30") DEF Next, Prepare, TypeOK, State
<1>. QED BY <1>1, <1>2, PTL DEF Spec
