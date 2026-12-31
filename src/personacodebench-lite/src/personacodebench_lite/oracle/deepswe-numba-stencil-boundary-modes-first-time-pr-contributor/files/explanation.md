# Why `@stencil('wrap')` works now: case `case-v1`

## Old behavior (actually run on the original commit)

The control passed: the default mode returned `[0, 421, 0]`. Then `@stencil('wrap')` was rejected
before any calculation: `Unsupported mode style wrap`. In `numba/stencils/stencil.py`, `_stencil`
raised this error for every mode except `constant`.

## What changed

- `numba/stencils/boundary.py` (new): one small function per mode that turns an index outside the
  array into a valid one. For `wrap` it is `idx % size`.
- `numba/stencils/stencil.py`: `_validate_mode` accepts the new modes, the kernel calls the boundary
  function for each index, and the loops cover the edges.
- `numba/stencils/stencilparfor.py`: the same for parallel code. This case does not use it.

## How the change causes the result (actually run: `[214, 421, 142]`)

The input is `[1, 2, 4]`, and the kernel is `a[-1] + 10*a[0] + 100*a[1]`.

| Position | Left | Middle | Right | Result |
|---|---|---|---|---|
| 0 | index -1 becomes 2, value 4 | 1 | 2 | 4 + 10 + 200 = 214 |
| 1 | 1 | 2 | 4 | 1 + 20 + 400 = 421 |
| 2 | 2 | 4 | index 3 becomes 0, value 1 | 2 + 40 + 100 = 142 |

In the default mode the loop skips positions 0 and 2, and they stay 0. With `wrap` the loop visits
all three, and `idx % size` keeps each index inside the array. The control still returns
`[0, 421, 0]`, so the default did not change.

The results are what the example printed. The steps in the table are my own calculation from the
code; the example does not print them.

## What this case does not establish

- It tests `wrap` on one small array of whole numbers. It does not test the other modes, several
  dimensions, `neighborhood`, `standard_indexing` or parallel code.
- From reading the code, not from a run: `reflect` and `symmetric` mirror an index only once. If it
  is still outside the array, `cval` is used, as the request says.
