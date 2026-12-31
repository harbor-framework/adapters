"""Follow the public example through the original State class."""
import inspect

from statemachine import State, StateChart

print("State parameters:", list(inspect.signature(State.__init__).parameters))
print("has get_state_data:", hasattr(StateChart, "get_state_data"))
try:
    State(initial=True, data={"count": 1})
except TypeError as error:
    print("State(initial=True, data={'count': 1}) -> TypeError:", error)


class Manual(StateChart):
    ready = State(initial=True)
    away = State()
    leave = ready.to(away)
    return_ready = away.to(ready)

    def __init__(self):
        self.count = 1
        super().__init__()


machine = Manual()
machine.count = 9
machine.send("leave")
print("a plain attribute after leaving:", machine.count)
machine.send("return_ready")
print("a plain attribute after returning:", machine.count)
