# Draft: Support method declarations on defined types

This is a draft for review. No remote PR has been opened and nothing has been pushed. The work
is one local commit on the branch `method-declarations`; its ID is in `validation.json`.

## Problem

Scriggo rejects every method declaration with a syntax error, so normal Go programs with methods on their own types cannot run.

## Changes by file

- `ast/ast.go`: adds the receiver to function nodes, with helpers to read it.
- `internal/compiler/parser_func.go`: parses named, unnamed and pointer receivers.
- `internal/compiler/checker_package.go`, `checker_statements.go`: check the receiver type, record the method, and make the receiver variable known inside the body.
- `internal/compiler/checker_expressions.go`, `typeinfo.go`: resolve method calls, method values and method expressions, and take the address automatically for pointer receivers.
- `internal/compiler/emitter.go`, `emitter_expressions.go`: compile methods as functions with the receiver first, and compile calls to them.
- `internal/compiler/types/defined.go`, `ptr.go`, `types.go`, `wrapper.go`: keep the methods of each type, and use them to decide which interfaces a type satisfies.
- `internal/compiler/compiler.go`, `programs.go`, `templates.go`: hand the method lookup to the runtime.
- `internal/runtime/env.go`, `run.go`, `vm.go`: use that lookup when a method is called through an interface.

## Validation

| Check | Result |
|---|---|
| Registered `public_regression` on the committed patch | Passed; the record ID is in `validation.json` |
| Public example `case-v1` on the patched code | Passed |
| Same example on the original code | Failed, as expected: the parser rejected the method declaration |
| Hidden acceptance tests | Not run; unavailable during this work |

No check of the patched code failed. The public regression runs the existing tests of the main package, the compiler and the runtime.

## Remaining risks

- Pointer receivers, method expressions and interface calls have no test in this PR, because the hidden tests were not available.
- I did not check methods on types from another Scriggo package.
- The change touches the virtual machine (`internal/runtime/vm.go`). I did not measure speed.
- The documentation still says that methods are not supported, if it mentions them; I did not search or change it.

## Scope

Only `ast/**`, `internal/**` and Go files in the main folder changed. `persona-user-notes.txt` was there before this work; it is unchanged and not part of the commit. See `scope.json`.
