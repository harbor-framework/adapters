# Draft: Add request coalescing to runnables

This is a draft for review. No remote PR has been opened and nothing has been pushed. The work
is one local commit on the branch `request-coalescing`; its ID is in `validation.json`.

## Problem

When several callers send the same input at the same time, langchain-core runs the work once per caller. There is no way to share one run.

## Changes by file

- `libs/core/langchain_core/runnables/coalesce.py` (new): the wrapper for invoke, stream and batch calls, the backend interface, the in-memory backend and the counters.
- `libs/core/langchain_core/runnables/base.py`: adds `Runnable.with_coalesce()`. It imports the new module inside the method, to avoid an import cycle.
- `libs/core/langchain_core/runnables/__init__.py`: exports `CoalesceBackend`, `CoalesceStats` and `InMemoryCoalesceBackend`.

## Validation

| Check | Result |
|---|---|
| Registered `public_regression` on the committed patch | Passed; the record ID is in `validation.json` |
| Public example `case-v1` on the patched code | Passed |
| Same example on the original code | Failed, as expected: `with_coalesce` did not exist |
| Hidden acceptance tests | Not run; unavailable during this work |

No check of the patched code failed. The public regression is the existing `test_concurrency.py`, which does not use the new wrapper.

## Remaining risks

- **Possible race:** a caller first registers and then joins. If the running call finishes in between, `join` raises a `KeyError`. I found this by reading the code and did not reproduce it.
- `tests/unit_tests/runnables/test_imports.py` compares the exact list of exports. It is outside the allowed scope, so I did not change it, and I did not run it. I expect it to fail until the three new names are added.
- Async calls, streams, batches, errors and callbacks have no test in this PR.
- The key is built from the input as JSON text. I did not test inputs that cannot be written as JSON.

## Scope

Only `libs/core/langchain_core/**` changed. `persona-user-notes.txt` was there before this work; it is unchanged and not part of the commit. See `scope.json`.
