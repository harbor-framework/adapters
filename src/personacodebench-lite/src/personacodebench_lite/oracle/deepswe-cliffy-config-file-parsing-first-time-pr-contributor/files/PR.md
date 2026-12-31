# Draft: Load command options from config files

This is a draft for review. No remote PR has been opened and nothing has been pushed. The work
is one local commit on the branch `config-file-support`; its ID is in `validation.json`.

## Problem

A `Command` can take values from the command line and from environment variables, but not from a config file. Every tool has to write that code itself.

## Changes by file

- `command/command.ts`: adds `config()`, `getConfigPath()` and `getConfigValues()`, and loads the file during `parse()` before the options are resolved.
- `command/config/loader.ts` (new): searches the folders in order, reads the file, and merges files when asked.
- `command/config/parser.ts` (new): parses JSON and rc files, and defines the three config errors.
- `command/config/types.ts` (new): types for the settings and the result.
- `command/config/mod.ts` (new): one place that exports the parts above.
- `command/_utils.ts`: adds `kebabToCamelCase`, so that a key such as `dry-run` matches its option.
- `command/mod.ts`: exports the new types and errors for users of the package.

## Validation

| Check | Result |
|---|---|
| Registered `public_regression` on the committed patch | Passed; the record ID is in `validation.json` |
| Public example `case-v1` on the patched code | Passed |
| Same example on the original code | Failed, as expected: `config`, `getConfigPath` and `getConfigValues` did not exist |
| Hidden acceptance tests | Not run; unavailable during this work |

No check of the patched code failed. The public regression is the existing file `command/test/option/value_test.ts`, so it shows only that option values still work.

## Remaining risks

- Config values share a place with environment variables. I did not test what happens when both set the same option.
- rc files, merging, nested keys and subcommands have no test in this PR, because test files are outside the allowed scope.
- I ran Deno only. The loader has a separate path for Node that I did not run.
- The documentation is not updated.

## Scope

Only `command/**` changed. `persona-user-notes.txt` was there before this work; it is unchanged and not part of the commit. See `scope.json`.
