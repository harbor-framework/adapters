# How the patch fixes the example, and what happens at the boundary

## The mechanism

- `statemachine/state.py`: `State` accepts `data` and keeps it as `_data_defaults`. These are only the
  starting values.
- `statemachine/state_data.py` (new): `StateDataStore` holds the active data. Each machine has its own
  store.
- `statemachine/engines/base.py`: `_init_state_data` runs when a state is entered, and
  `_cleanup_state_data` when it is left.
- `statemachine/statemachine.py`: `get_state_data` asks the store.

For the earlier example:
1. **Enter `ready`.** `init_state` builds a new dict and copies each starting value into it with
   `deepcopy`. The result is `{'count': 1}`.
2. **Change to 9.** `get_state_data` returns this active dict itself, so the change is kept.
3. **Leave.** `clear_state` removes the dict from the store. `get_state_data` now returns `None`.
4. **Return.** `init_state` builds another new dict from the starting values, which were never touched.
   `count` is 1 again.

The dict from step 1 still exists if you kept it, and it still says 9. It is just no longer the active
one. `case-v1` passes on the current code.

## The boundary: two machines of the same class

1. Both machines share the same `State` object for `ready`, and so the same starting values.
2. Each machine creates its own `StateDataStore`, and each store builds its own dict on entry.
3. Changing `count` through the first machine writes to the first dict only. The second still has 1.

I ran `case-v1-boundary` on the current code. It passed with `first: {'count': 9}`,
`second: {'count': 1}` and `distinct_mappings: true`.

## What already worked, and what is new

- **Already worked:** entering and leaving states, and states without data. For a state without `data`,
  `init_state` returns at once, so nothing changes for old machines.
- **New:** the data itself. On the original code the boundary example failed at the declaration, for the
  same reason as the first one.

## Why this is not hardcoded

The code loops over whatever keys and values the state declares. `count`, 1 and 9 do not appear in it.

## Limits

- Changing the dict directly skips the checks. `set_state_data` checks the key and the type and records
  the change; writing into the dict does not.
- Returning through a history state is different on purpose: it brings the saved data back instead of
  the starting values. This example does not test that.
- Nested and parallel states, pickling and diagrams are not checked here. The existing public tests
  passed, but they do not use `data`.
