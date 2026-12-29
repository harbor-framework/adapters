<1> USE N \in Nat
<1>1. Init => Inv
  BY SMTT("r30") DEF P, Inv, TypeOK, IInv, After, LL, ProcSet, Init
<1>2. Inv /\ [Next]_vars => Inv'
  <2> SUFFICES ASSUME Inv, [Next]_vars PROVE Inv'
    OBVIOUS
  <2>1. TypeOK'
    <3>1. CASE UNCHANGED vars
      BY <3>1, SMTT("r30") DEF Inv, vars, TypeOK
    <3>2. SUFFICES ASSUME NEW self \in P, p(self) PROVE TypeOK'
      BY <3>1 DEF Next
    <3>3. CASE p1(self)
      BY <3>3, SMTT("r30") DEF p1, P, TypeOK, Inv, LL
    <3>4. CASE p2(self)
      BY <3>4, SMTT("r30") DEF p2, P, TypeOK, Inv, LL
    <3>5. CASE p3(self)
      BY <3>5, SMTT("r30") DEF p3, P, TypeOK, Inv, LL
    <3>6. CASE p4(self)
      BY <3>6, SMTT("r30") DEF p4, P, TypeOK, Inv, LL
    <3>7. CASE p5(self)
      <4>1. unread[self] # {} => nxt'[self] \in unread[self]
        BY <3>7, SMTT("r30") DEF p5, TypeOK, Inv
      <4>2. pc'[self] = "p6" => nxt'[self] # self
        BY <3>7, <4>1, SMTT("r30") DEF p5, TypeOK, Inv
      <4>3. QED
        BY <3>7, <4>1, <4>2, SMTT("r30") DEF p5, TypeOK, Inv
    <3>8. CASE p6(self)
      BY <3>8, SMTT("r30") DEF p6, P, TypeOK, Inv, LL
    <3>9. CASE cs(self)
      BY <3>9, SMTT("r30") DEF cs, P, TypeOK, Inv, LL
    <3>10. CASE p7(self)
      BY <3>10, SMTT("r30") DEF p7, P, TypeOK, Inv, LL
    <3>11. QED
      BY <3>2, <3>3, <3>4, <3>5, <3>6, <3>7, <3>8, <3>9, <3>10, SMTT("r30") DEF p
  <2>2. ASSUME NEW i \in P PROVE IInv(i)'
    <3>1. CASE UNCHANGED vars
      BY <3>1, SMTT("r30") DEF Inv, vars, IInv, After, LL
    <3>2. SUFFICES ASSUME NEW self \in P, p(self) PROVE IInv(i)'
      BY <3>1 DEF Next
    <3>3. CASE p1(self)
      BY <3>3, SMTT("r30") DEF p1, P, TypeOK, Inv, IInv, After, LL
    <3>4. CASE p2(self)
      BY <3>4, SMTT("r30") DEF p2, P, TypeOK, Inv, IInv, After, LL
    <3>5. CASE p3(self)
      BY <3>5, SMTT("r30") DEF p3, P, TypeOK, Inv, IInv, After, LL
    <3>6. CASE p4(self)
      BY <3>6, SMTT("r30") DEF p4, P, TypeOK, Inv, IInv, After, LL
    <3>7. CASE p5(self)
      BY <3>7, SMTT("r30") DEF p5, P, TypeOK, Inv, IInv, After, LL
    <3>8. CASE p6(self)
      BY <3>8, SMTT("r30") DEF p6, P, TypeOK, Inv, IInv, After, LL
    <3>9. CASE cs(self)
      BY <3>9, SMTT("r30") DEF cs, P, TypeOK, Inv, IInv, After, LL
    <3>10. CASE p7(self)
      BY <3>10, SMTT("r30") DEF p7, P, TypeOK, Inv, IInv, After, LL
    <3>11. QED
      BY <3>2, <3>3, <3>4, <3>5, <3>6, <3>7, <3>8, <3>9, <3>10, SMTT("r30") DEF p
  <2>3. QED
    BY <2>1, <2>2 DEF Inv
<1>3. Inv => MutualExclusion
  BY SMTT("r30") DEF P, Inv, TypeOK, IInv, After, LL, MutualExclusion
<1>4. QED
  BY ONLY <1>1,<1>2,<1>3,PTL DEF Spec
