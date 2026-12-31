# Why `lazy()` resolves once: case `case-v1`

## Old behavior (actually run on the original commit)

The control step passed: an item with an optional string parsed as usual. Then the example stopped
with `MISSING_REQUIRED_API: schema lazy factory absent`. `src/schema/index.ts` exported no `lazy`,
so there was no way to refer to a schema that is defined later.

## What changed for this case

- `src/schema/lazy/schema.ts` (new): the class `LazySchema` with `type`, `resolve()` and `check()`.
- `src/schema/lazy/schema_.ts` (new): the function `lazy()` and the builder methods, such as
  `optional()` and `hidden()`.
- `src/schema/index.ts`: exports them.

The other changed files let the actions (parse, format, update, DTO, JSON Schema, Zod) work with a
lazy schema. This case does not use them.

## How the change causes the result (actually run: passed)

1. `lazy(() => { calls += 1; return target })` stores the function. It does not call it, so `calls`
   is still 0. The constructor sets `type` to `'lazy'`.
2. The first `resolve()` finds nothing stored, calls the function and keeps the result. `calls` is 1.
3. The second `resolve()` finds the stored schema and returns it. `calls` stays 1.
4. Both calls return the stored object itself, not a copy, so both are identical to `target`.

Waiting until the first `resolve()` is what makes recursion possible: a schema can name itself
before its definition is finished.

## What this case does not establish

- `target` is a plain string schema. The case has no recursion and runs no action.
- From reading the code, not from a run: if the function returns `undefined`, nothing counts as
  stored, so the next `resolve()` calls it again. `check()` rejects such a schema with
  `schema.lazy.invalidResolution`.
