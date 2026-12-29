<1>1. i \in i .. j /\ \A x \in i .. j : i <= x
  OBVIOUS
<1>2. j \in i .. j /\ \A x \in i .. j : x <= j
  OBVIOUS
<1>3. Min(i .. j) \in i .. j /\ Min(i .. j) <= i
  BY <1>1 DEF Min
<1>4. Max(i .. j) \in i .. j /\ j <= Max(i .. j)
  BY <1>2 DEF Max
<1>5. QED
  BY <1>1, <1>2, <1>3, <1>4
