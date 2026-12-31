# How the patch fixes the example, and what happens at the boundary

## The mechanism

`coalesceValues` in `pkg/chart/common/util/coalesce.go` has two new lines, just before the loop:

```go
strategies := ExtractMergeStrategies(ch.Annotations())
applyStrategies(v, vc, strategies)
```

For the earlier example:
1. `ExtractMergeStrategies` reads the annotation. The path is `items`, and the strategy is `append`.
2. `applyStrategies` finds the user's array `[user]` and the chart's array `[default]`.
3. It copies the chart's array, and `appendArrays` joins both: first the defaults, then the user's
   elements. The result `[default, user]` is written into the user values.
4. The old loop runs as before. It sees that the user has `items` and leaves it alone. The old rule "the
   user's value wins" now keeps the joined array.

`case-v1` passes on the current code: `["default","user"]`.

## The boundary: the user gives an empty array

1. The user has `items`, and its value is an array with no elements. In `getNestedArray` this is an empty
   array, not `nil`, so `applyStrategies` goes on.
2. `appendArrays` joins `[default]` and `[]`. The result is `[default]`.
3. The loop leaves it alone.

I ran `case-v1-boundary` on the current code. The control still gave `["user"]`, and the annotated chart
gave `["default"]`.

## What already worked, and what is new

- **Already worked:** a chart without annotations. `ExtractMergeStrategies` returns nothing, and
  `applyStrategies` returns at once, so arrays are still replaced. Both controls show this.
- **New:** reading the annotation and joining the arrays. On the original code the boundary example gave
  `[]`, because the empty array replaced the default.

This is a real change for users of an annotated chart: an empty array no longer clears the list.

## Why this is not hardcoded

The path comes from the annotation, and the elements come from the two arrays. `items`, `default` and
`user` do not appear in the source.

## Limits

- `append` does not remove duplicates. If the user repeats a default, it appears twice. This follows from
  `appendArrays`; I did not run it.
- To clear a list in an annotated chart, `null` should still work, because the loop deletes the key. I
  read this in the code; I did not run it.
- The `merge` strategy, global values, upgrades, the command line flags and the lint warnings are part of
  the patch, but these examples do not check them. The existing tests in `pkg/chart/common/util` passed.
