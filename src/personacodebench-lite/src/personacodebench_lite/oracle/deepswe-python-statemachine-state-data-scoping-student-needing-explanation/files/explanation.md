# Where the original code first goes wrong

This describes the original code only. Nothing has been changed yet.

## The rule

A state declared with `data={'count': 1}` owns that data. You can change `count` to 9 while the state is
active. When the machine leaves the state, the data is gone. When it comes back, `count` is 1 again.

## What I actually ran on the original code

| Step | Observed value |
|---|---|
| Parameters of `State` | `name, value, initial, final, parallel, states, history, enter, exit, invoke, donedata, _callbacks` |
| `State(initial=True, data={'count': 1})` | `TypeError: State.__init__() got an unexpected keyword argument 'data'` |
| `StateChart` has `get_state_data` | no |

The public check `case-v1` agrees. Its control step passed (a state machine without data works), and
then it reported `MISSING_API: State(data=...) is not available`.

## The first deviation

It is the declaration of `ready`. `State.__init__` in `statemachine/state.py` has no parameter `data`, so
Python raises the `TypeError` while the class is being defined. No machine exists yet, so there is no
`count` that could be 1, 9 or anything else.

## The related old way

Without this feature, people keep such a value on the machine itself. I ran that:

| Step | `machine.count` |
|---|---|
| Set to 9 while in `ready` | 9 |
| After leaving `ready` | 9 |
| After returning to `ready` | 9 |

This is the real gap. The value belongs to the machine, not to the state, so nothing removes it on exit
and nothing sets it back to 1 on entry. You would have to write both steps yourself for every state.

## Prediction, not something I ran

If `State` only accepted `data` and stored it, the example would still fail. All machines of one class
share the same `State` objects, so a change in one machine would be visible in the others.
