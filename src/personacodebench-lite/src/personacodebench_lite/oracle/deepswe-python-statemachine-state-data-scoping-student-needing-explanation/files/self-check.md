# Self-check

## Question 1: predict the result

What does each `print` show?

```python
class Cart(StateChart):
    open = State(initial=True, data={"items": []})
    paid = State()
    pay = open.to(paid)
    reopen = paid.to(open)

cart = Cart()
first = cart.get_state_data(cart.open)
first["items"].append("tea")
cart.send("pay")
print(cart.get_state_data(cart.open))
cart.send("reopen")
print(cart.get_state_data(cart.open))
print(first)
```

## Question 2: find the error

A classmate simplifies the last lines of the loop in `StateDataStore.init_state`, in
`statemachine/state_data.py`:

```python
elif callable(val):
    data[key] = val()
else:
    data[key] = val
```

Which rule of the task does this break? Name the exact place, and give an input that shows it.

---

## Answers

### Answer 1

`None`, then `{'items': []}`, then `{'items': ['tea']}`.

The current code is:

```python
self._data.pop(state_id, None)   # in clear_state, on exit
data[key] = deepcopy(val)        # in init_state, on entry
```

Leaving `open` removes its data. Entering it again copies the starting value, which is still an empty
list. `first` is the old dict. Nobody changed it after "tea" was added, so it still has it.

I ran this code, and it printed these three values.

### Answer 2

The error is in the last line: `data[key] = val` should be `data[key] = deepcopy(val)`. It breaks the rule
that data starts as a **fresh copy of the defaults**.

A number would not show it, because `count = 9` replaces the value in the dict. A list does. With the
`Cart` above, `append("tea")` would change the starting list itself. After `reopen`, the data would be
`{'items': ['tea']}`, and a second `Cart` would start with "tea" as well. The current code gives
`{'items': []}`.

This answer is a prediction from reading the code. I did not run the changed line.
