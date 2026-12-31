"""Confirm the reference answer of question 1 on the current code."""
from statemachine import State, StateChart


class Cart(StateChart):
    open = State(initial=True, data={"items": []})
    paid = State()
    pay = open.to(paid)
    reopen = paid.to(open)


cart = Cart()
first = cart.get_state_data(cart.open)
first["items"].append("tea")
cart.send("pay")
print("while paid:", cart.get_state_data(cart.open))
cart.send("reopen")
print("after reopening:", cart.get_state_data(cart.open))
print("the first dict:", first)
