# Why `n.Next()` works now: case `case-v1`

## Old behavior (actually run on the original commit)

The control program ran. The example did not build:
`syntax error: method declarations are not supported in this release of Scriggo`, at line 5,
column 6. That is the `(` before `n Number`. The parser raised this error on purpose, in
`internal/compiler/parser_func.go`, so no later step ever saw the method.

## What changed for this case

- `internal/compiler/parser_func.go`: `parseMethodReceiver` reads `(n Number)` instead of failing.
- `ast/ast.go`: a function node now has a `Receiver`.
- `internal/compiler/checker_package.go` and `types/defined.go`: record the method on the type.
- `internal/compiler/checker_expressions.go`: finds the method for `n.Next`.
- `internal/compiler/emitter.go`: compiles the method and the call.

The changes in `internal/runtime`, `types/wrapper.go`, `types/ptr.go`, `programs.go` and
`templates.go` are for interfaces and pointers. This case does not need them.

## How the change causes the result (actually run: output `42`)

1. The parser stores `n Number` as the receiver and `Next` as the method name.
2. The checker treats the method as a function with the receiver as its first parameter:
   `func(Number) int`. `AddMethodToDefinedType` records it on `Number`.
3. For `n.Next()`, the checker finds `Next` on `Number` and marks the call as a Scriggo method call.
4. The compiler has stored the method under the name `Number.Next`. `emitScriggoMethodCall` puts `n`
   in front of the arguments and calls that function.
5. The body computes `int(41) + 1`, so `println` prints `42`.

## What this case does not establish

- It has one value receiver on one integer type. It does not test pointer receivers, method
  expressions such as `Number.Next`, or interfaces.
- It does not test methods on a type from another Scriggo package. From reading the code, not from a
  run: the call looks the method up in the current package, so this needs its own check.
