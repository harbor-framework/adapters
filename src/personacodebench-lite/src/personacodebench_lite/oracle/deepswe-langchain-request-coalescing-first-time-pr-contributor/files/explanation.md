# Why two equal calls run once now: case `case-v1`

## Old behavior (actually run on the original commit)

The control step passed: a plain runnable returned 14. Then the example stopped with
`MISSING_REQUIRED_API: with_coalesce`. `Runnable` in
`libs/core/langchain_core/runnables/base.py` had no such method, and nothing else in the class
joined equal calls.

## What changed

- `runnables/coalesce.py` (new): `RunnableCoalesce`, the wrapper; `InMemoryCoalesceBackend`, which
  remembers running calls; and the types `CoalesceBackend` and `CoalesceStats`.
- `runnables/base.py`: `Runnable.with_coalesce()`, which creates the wrapper.
- `runnables/__init__.py`: exports the three public types.

## How the change causes the result (actually run: results `[14, 14]`, 1 execution)

1. The first `invoke(7)` turns the input into a text key and calls `register(key)`. No call with
   this key is running, so it returns `True`, and the body starts. It waits at the gate.
2. The second `invoke(7)` makes the same key. `register` finds the running call, adds 1 to
   `coalesced`, and returns `False`. This caller does not run the body. It waits in `join(key)`.
3. The example sees `coalesced` go up and opens the gate. The first caller gets 14 and calls
   `complete(key, result=14)`. That stores the result and wakes the waiting caller.
4. Both return 14, and the body has run once. `complete` also removes the key, so a later
   `invoke(7)` would run again.

A lock protects `register` and `complete`, so two threads cannot both become the first caller.

## What this case does not establish

- It uses two threads and `invoke` only. It does not test async calls, streams, batches, errors,
  callbacks or `coalesce_clear()`.
- From reading the code, not from a run: there is a short gap between `register` and `join`. If the
  first caller finishes inside that gap, the key is already gone and `join` raises a `KeyError`.
  In this case the gate stays closed until the second caller has registered, so the gap is unlikely
  to matter here.
