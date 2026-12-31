# Self-check

## Question 1: predict the result

A chart has the annotation `helm.sh/merge-strategy/app.args: append` and these defaults:

```yaml
app:
  args: ["--log"]
tags: ["base"]
```

The user gives:

```yaml
app:
  args: ["--port=80"]
tags: ["mine"]
```

What are `app.args` and `tags` after `CoalesceValues`?

## Question 2: find the error

A classmate changes one line in `applyStrategies`, in `pkg/chart/common/util/coalesce.go`:

```go
case mergeStrategyAppend:
    merged = appendArrays(userArr, chartArr)
```

Which rule of the task does this break? Name the exact place, and give an input that shows it.

---

## Answers

### Answer 1

`app.args` is `["--log", "--port=80"]`, and `tags` is `["mine"]`.

The current code is:

```go
for path, ms := range strategies {
    parts := strings.Split(path, ".")
    userArr := getNestedArray(userVals, parts)
```

The path `app.args` is split at the dot, so the code finds the array inside `app` and joins it. `tags` has
no annotation, so the user's array replaces the default, as Helm always did.

I ran this on the current code, and the result was
`map[app:map[args:[--log --port=80]] tags:[mine]]`.

### Answer 2

The error is the order of the two arguments: it should be `appendArrays(chartArr, userArr)`. The task says
that `append` puts the **chart defaults before the user elements**.

The first example shows it: with the default `[default]` and the user value `[user]`, the current code
gives `[default, user]`. The changed line would give `[user, default]`.

The boundary example would not show it, because one of the two arrays is empty and the order does not
matter.

This answer is a prediction from reading the code. I did not run the changed line.
