    <2> SUFFICES ASSUME NEW i \in Int, Divides(i, m)
                 PROVE Divides(i, n) <=> Divides(i, n - m)
      OBVIOUS
    <2>1. PICK u \in Int : m = i * u
      BY DEF Divides
    <2>2. ASSUME Divides(i, n) PROVE Divides(i, n - m)
      <3>1. PICK v \in Int : n = i * v
        BY <2>2 DEF Divides
      <3>2. (v - u) \in Int /\ n - m = i * (v - u)
        BY <2>1, <3>1
      <3>3. QED
        BY <3>2 DEF Divides
    <2>3. ASSUME Divides(i, n - m) PROVE Divides(i, n)
      <3>1. PICK v \in Int : n - m = i * v
        BY <2>3 DEF Divides
      <3>2. n = i * v + i * u
        BY <2>1, <3>1
      <3>3. i * (v + u) = i * v + i * u
        OBVIOUS
      <3>4. (v + u) \in Int /\ n = i * (v + u)
        BY <3>2, <3>3
      <3>5. QED
        BY <3>4 DEF Divides
    <2>4. QED
      BY <2>2, <2>3
