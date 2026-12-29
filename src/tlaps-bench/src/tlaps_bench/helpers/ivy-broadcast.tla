  <2>1. PICK n \in Node, s \in Node : ReceiveMsg(n, s)
    BY <1>3
  <2>2. rcvMsg' \in [Node -> [Node -> BOOLEAN]]
    BY <2>1 DEF ReceiveMsg
  <2>3. accept' \in [Node -> BOOLEAN]
    BY <2>1 DEF ReceiveMsg
  <2>4. sentMsg' \in [Node -> [Node -> BOOLEAN]]
    BY <2>1 DEF ReceiveMsg, SendAllFrom
  <2>5. QED
    BY <2>2, <2>3, <2>4
