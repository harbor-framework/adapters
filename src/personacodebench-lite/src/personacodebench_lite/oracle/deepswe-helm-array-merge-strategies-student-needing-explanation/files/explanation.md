# Where the original code first goes wrong

This describes the original code only. Nothing has been changed yet.

## The rule

The chart says `helm.sh/merge-strategy/items: append`. Its default is `[default]`, and the user gives
`[user]`. The result must be `["default","user"]`.

## What I actually ran on the original code

The public check `case-v1` rendered both charts. The chart without the annotation gave `["user"]`, as
expected. The annotated chart also gave `["user"]`, so the annotation made no difference.

I also called `CoalesceValues`, the function that combines the values, with the annotated chart:

| User values | Result |
|---|---|
| none | `items: [default]` |
| `items: [user]` | `items: [user]` |
| `items: []` | `items: []` |

A search for `merge-strategy` in the Go files under `pkg`, `cmd` and `internal` found nothing.

## The first deviation

It is in `coalesceValues` in `pkg/chart/common/util/coalesce.go`. For each default value the code asks
whether the user has the same key:

```go
for key, val := range vc {
    if value, ok := v[key]; ok {
        if value == nil && !merge {
            delete(v, key)
        } else if dest, ok := value.(map[string]any); ok {
            ...
        }
    } else {
        v[key] = val
    }
}
```

With `key = "items"`:
1. The user has `items`, so `ok` is true, and the default is not copied.
2. The value is not `nil`.
3. The value is an array, not a map, so the second case does not fit either.
4. Nothing happens. `v["items"]` stays `[user]`, and `[default]` is dropped.

Step 4 is the first wrong value. Before it, all inputs are correct: the defaults are `[default]`, the
user values are `[user]`, and the annotation is in the chart.

## Why this violates the rule

Maps are combined key by key, but an array counts as one value, and the user's value wins. That is right
for a chart without the annotation. Here the chart asks for something else, and no code reads it.
