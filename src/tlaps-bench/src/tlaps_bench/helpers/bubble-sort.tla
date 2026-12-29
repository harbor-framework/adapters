    <3>0. IsPermOf(A, A0)
      BY DEF RealInv, Lbl_1, Lbl_2
    <3>1. CASE Lbl_1
      <4>1. pc' = "Done" => IsSorted(A')
        BY <3>1, SMTT("r5") DEF Lbl_1, TypeOK, RealInv, IsSorted
      <4>2. pc' = "Lbl_2" =>
              IsSortedTo(A', j'-1) /\ IsSortedFromTo(A', j', i'+1)
        BY <3>1, SMTT("r5") DEF Lbl_1, TypeOK, RealInv, IsSortedFromTo
      <4>3. QED
        BY <3>1, <3>0, <4>1, <4>2, SMTT("r5") DEF Lbl_1, TypeOK, RealInv
    <3>2. CASE Lbl_2 /\ j > 1 /\ A[j-1] > A[j]
      <4>1. IsPermOf(A', A0')
        BY <3>0, <3>2, <2>1, IsPermOfExchange, IsPermOfTransitive, SMTT("r5")
           DEF Lbl_2, RealInv, TypeOK
      <4>2. IsSortedTo(A', j'-1)
        BY <3>2, SMTT("r5") DEF Lbl_2, TypeOK, RealInv, IsSortedTo
      <4>3. IsSortedFromTo(A', j', i'+1)
        BY <3>2, SMTT("r5") DEF Lbl_2, RealInv, TypeOK, IsSortedFromTo
      <4>4. \A p \in 1..(j'-1), q \in (j'+1)..(i'+1) : A'[p] =< A'[q]
        BY <3>2, SMTT("r5") DEF Lbl_2, TypeOK, RealInv, IsSortedTo
      <4>5. QED
        BY <3>2, <4>1, <4>2, <4>3, <4>4, SMTT("r5") DEF RealInv, Lbl_2, TypeOK
    <3>3. CASE Lbl_2 /\ ~(j > 1 /\ A[j-1] > A[j])
      <4>1. IsSortedTo(A, i+1)
        <5> SUFFICES ASSUME NEW p \in 1..(i+1), NEW q \in 1..(i+1), p =< q
                     PROVE A[p] =< A[q]
          BY DEF IsSortedTo
        <5>1. CASE q < j
          BY <3>3, <5>1, SMTT("r2") DEF RealInv, Lbl_2, IsSortedTo, TypeOK
        <5>2. CASE p >= j
          BY <3>3, <5>2, SMTT("r2") DEF RealInv, Lbl_2, IsSortedFromTo, TypeOK
        <5>3. CASE p < j /\ q > j
          BY <3>3, <5>3, SMTT("r2") DEF RealInv, Lbl_2, TypeOK
        <5>4. CASE p < j /\ q = j
          <6>1. A[p] =< A[j-1]
            BY <3>3, <5>4, SMTT("r2") DEF RealInv, Lbl_2, IsSortedTo, TypeOK
          <6>2. A[j-1] =< A[j]
            BY <3>3, <5>4, SMTT("r2") DEF RealInv, Lbl_2, TypeOK
          <6>. QED BY <6>1, <6>2, <5>4, <3>3, SMTT("r2") DEF TypeOK, RealInv, Lbl_2
        <5>. QED BY <5>1, <5>2, <5>3, <5>4, SMTT("r2") DEF RealInv, TypeOK, Lbl_2
      <4>2. QED
        BY <3>3, <4>1, <3>0, SMTT("r5") DEF RealInv, Lbl_2
    <3>. QED BY <3>1, <3>2, <3>3
