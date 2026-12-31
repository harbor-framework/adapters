# Why `require("demo")` finds the module now: case `module-path-v1`

## Old behavior (actually run on the original commit)

The program built, but the script stopped with exit code 99 and this message:
`cannot read source file: .../entry/demo/index.abs: ... no such file or directory`.

The module was in `lib/demo/index.abs`, and `ABS_MODULE_PATH` pointed to `lib`. In
`evaluator/functions.go`, `requireFn` did only one thing with the name:
`file = filepath.Join(env.Dir, file)`. `env.Dir` is the folder of the running script, `entry`.
Nothing read `ABS_MODULE_PATH`, so `lib` was never tried.

## What changed

- `util/util.go`: `ParseModuleSearchPaths` turns `ABS_MODULE_PATH` into a clean list of folders,
  and `ModulePathCandidates` lists the possible files in order.
- `evaluator/module_loader.go` (new): `resolveRequireModulePath` reads the variable and calls
  `buildModuleResolution`, which picks the first candidate that exists. The file also holds the
  cache functions, the cycle check and the tracing.
- `evaluator/functions.go`: `requireFn` uses that result instead of the single join.
- `repl/repl.go`: `--module-path` and `--module-debug`. This case does not use them.

## How the change causes the result (actually run: exit code 0, output `42`)

1. `demo` has no `.abs` ending, so it becomes `demo/index.abs`, as before.
2. The candidates are `entry/demo/index.abs` first and `lib/demo/index.abs` second.
3. The first does not exist. The second does, so it is loaded and cached under its full path.
4. The module returns `{"answer": 42}`, and the script prints `42`.

The script folder still comes first, so a module next to the script wins over the search path.

## What this case does not establish

- It loads one module once. It does not test cache reuse, cyclic imports, tracing, quoted or
  repeated entries, or the two script flags.
- From reading the code, not from a run: when no candidate exists, the first one is used, so the
  error message should still name the script folder.
