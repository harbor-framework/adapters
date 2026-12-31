# Draft: Make module loading deterministic and searchable

This is a draft for review. No remote PR has been opened and nothing has been pushed. The work
is one local commit on the branch `module-search-path`; its ID is in `validation.json`.

## Problem

`require()` looks only in the folder of the running script. `ABS_MODULE_PATH` is ignored, cyclic imports give no clear error, and nobody can see what is cached.

## Changes by file

- `evaluator/module_loader.go` (new): finds the module file, and holds the cache functions, the cycle check and the debug tracing. It is separate because `functions.go` is already very long.
- `evaluator/functions.go`: makes `require()` and `source()` use the new search, registers the three cache functions, and restores the nesting level after errors.
- `util/util.go`: splits and cleans `ABS_MODULE_PATH`, removes duplicate folders, and lists candidate files in order.
- `repl/repl.go`: reads `--module-path` and `--module-debug`, and finds the script path even after unknown flags. `BeginRepl` keeps its signature.

## Validation

| Check | Result |
|---|---|
| Registered `public_regression` on the committed patch | Passed; the record ID is in `validation.json` |
| Public example `module-path-v1` on the patched code | Passed |
| Same example on the original code | Failed, as expected: the module in the search path was not found |
| Hidden acceptance tests | Not run; unavailable during this work |

No check of the patched code failed. 

## Remaining risks

- The public tests cover only `TestRequire` in `evaluator`; `repl` and `runner` have no test files. The script flags therefore have no test here.
- I did not run cyclic imports, cache reset or debug tracing.
- Files that rely on `source()` now also use the new search, so a file could be found in a place that was not searched before.
- I did not check Windows paths.

## Scope

Only `evaluator/`, `repl/` and `util/` changed. `persona-user-notes.txt` was there before this work; it is unchanged and not part of the commit. See `scope.json`.
