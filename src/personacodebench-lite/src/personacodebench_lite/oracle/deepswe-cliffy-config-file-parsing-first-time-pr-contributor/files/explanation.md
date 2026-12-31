# Why the config file is read now: case `case-v1`

## Old behavior (actually run on the original commit)

The control step passed: `--port 123` was parsed as the number 123. Then the example stopped with
`MISSING_REQUIRED_API: config, getConfigPath, getConfigValues`. The `Command` class in
`command/command.ts` had none of these methods, so `sanity.json` was never opened.

## What changed

- `command/command.ts`: the three public methods, and `loadConfigFile`, which runs during `parse()`.
- `command/config/` (new): `loader.ts` finds and reads the file, `parser.ts` parses JSON and rc
  files and defines the errors, `types.ts` has the types, and `mod.ts` exports them.
- `command/_utils.ts`: `kebabToCamelCase`, used to match config keys with option names.
- `command/mod.ts`: exports the new types and errors.

## How the change causes the result (actually run: passed)

In the case, D is the directory that holds `sanity.json`. The check script creates a temporary folder
and uses its subfolder `found` as D, so its output shows a path that ends in `found/sanity.json`.

1. `config({name: "sanity", searchPaths: [D]})` only stores the settings.
2. `parse([])` calls `loadConfigFile`. `loadConfig` looks for `D/sanity.json`, then for `D/.sanityrc`.
   The first one exists, so `getConfigPath()` returns `D/sanity.json`.
3. The JSON gives `{port: 8080}`. This is what `getConfigValues()` returns.
4. `findOptionForConfigKey` finds the option `port`. Its type is `number`, and 8080 already is a
   number, so `validateConfigValue` returns it unchanged.
5. The value is stored in `ctx.env`, the place where values from environment variables go. The
   normal parsing then puts it into `options.port`.

## What this case does not establish

- It passes no command line value. From reading the code, not from a run: a value on the command
  line should win, because values in `ctx.env` are only used when the option was not given.
- It does not test rc files, merged files, nested keys, wrong types or subcommands.
- It ran with Deno only, not with Node or Bun.
