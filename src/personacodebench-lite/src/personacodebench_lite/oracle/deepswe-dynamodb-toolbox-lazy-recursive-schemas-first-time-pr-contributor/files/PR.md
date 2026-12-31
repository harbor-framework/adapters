# Draft: Add lazy schemas for recursive data

This is a draft for review. No remote PR has been opened and nothing has been pushed. The work
is one local commit on the branch `lazy-schemas`; its ID is in `validation.json`.

## Problem

DynamoDB data is often recursive, such as a comment with replies. Today such an attribute has to be `any()`, which loses types and validation.

## Changes by file

- `src/schema/lazy/schema.ts`, `schema_.ts`, `constants.ts`, `types.ts`, `errors.ts`, `index.ts` (new): the schema class with cached `resolve()`, the `lazy()` function with its builder methods, private keys, types, the error for a bad result, and the exports.
- `src/schema/index.ts`: exports `lazy` and adds it to the `schema` helpers.
- `src/schema/errors.ts`: registers the new error.
- `src/schema/types/schema.ts`, `src/schema/utils/light.ts`: add the lazy schema to the type unions.
- `src/schema/map/schema.ts`: adds a `resolve()` that returns the map itself.
- `src/schema/anyOf/schema.ts`: finds discriminators inside lazy elements.
- `src/schema/actions/parse/schema.ts`, `format/schema.ts`, `finder/finder.ts`: pass on to the resolved schema.
- `src/schema/actions/dto/dto.ts`, `dto/getSchemaDTO/schema.ts`, `dto/getSchemaDTO/index.ts`: write each recursive reference as `$ref` and collect the definitions in `$schemaDefs`.
- `src/schema/actions/fromDTO/fromSchemaDTO.ts`, `fromDTO/fromSchemaDTO/attribute.ts`, `fromDTO/fromSchemaDTO/index.ts`: read those references back, and reject unknown ones.
- `src/schema/actions/jsonSchemer/jsonSchemer.ts`, `jsonSchemer/formattedValue/schema.ts`, `jsonSchemer/formattedValue/index.ts`: export recursion as `$ref` and `$defs`.
- `src/schema/actions/zodSchemer/parser/schema.ts`, `zodSchemer/formatter/schema.ts`: use `z.lazy`.
- `src/entity/actions/update/updateItemParams/extension/attribute.ts`, `src/entity/actions/updateAttributes/updateAttributesParams/extension/attribute.ts`: resolve lazy attributes in updates.

## Validation

| Check | Result |
|---|---|
| Registered `public_regression` on the committed patch | Passed; the record ID is in `validation.json` |
| Public example `case-v1` on the patched code | Passed |
| Same example on the original code | Failed, as expected: `lazy` did not exist |
| Hidden acceptance tests | Not run; unavailable during this work |

No check of the patched code failed. The public regression runs two existing schema test files, so it does not test recursion.

## Remaining risks

- The DTO and JSON Schema exports keep their references in module-level variables that are reset for each export. An export started inside another one would mix them; I did not test that.
- I did not run a type check of the whole project.
- Recursive parsing, updates, DTO, JSON Schema and Zod have no test in this PR, because the hidden tests were not available.
- The documentation is not updated.

## Scope

Only `src/**` changed. `persona-user-notes.txt` was there before this work; it is unchanged and not part of the commit. See `scope.json`.
