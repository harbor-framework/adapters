      <3>1. ~lockcs(Other(self))
        BY <2>4 DEF a3, Inv, Other
      <3>2. lock_translation = 1
        BY <2>4, <3>1 DEF a3, Other
      <3>3. L!l1(self)
        BY <2>4, <3>2 DEF a3, L!l1, TypeOK
      <3>4. QED
        BY <2>4, <3>3
