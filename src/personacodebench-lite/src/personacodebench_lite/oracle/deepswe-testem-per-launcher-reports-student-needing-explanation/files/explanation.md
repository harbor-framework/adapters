# Where the original code first goes wrong

This describes the original code only. Nothing has been changed yet.

## The rule

`Launcher.sanitizeLauncherName('Chrome/Headless  Stable')` must return
`'Chrome_Headless_Stable'`. There are two spaces before `Stable`. The request says that each
unsafe character becomes one underscore, and that a run of spaces becomes one underscore.

## What I actually ran on the original code

| Step | Observed value |
|---|---|
| Input | `'Chrome/Headless  Stable'` |
| `new Launcher(input, ...).name` | `'Chrome/Headless  Stable'` |
| `typeof Launcher.sanitizeLauncherName` | `'undefined'` |
| Calling it | `TypeError: Launcher.sanitizeLauncherName is not a function` |

The public check `case-v1` agrees. Its control step passed (`testem --help` works), and then it
reported `MISSING_API` with exit code 3.

## The first deviation

It happens at the lookup of `Launcher.sanitizeLauncherName`, before any character is
replaced. In `lib/launcher.js` the class has no static methods at all, so the lookup gives
`undefined`, and calling `undefined` throws. There is no wrong text to inspect, because no
text is ever produced.

## The related old path

- **The name is stored as it is.** The constructor in `lib/launcher.js` runs
  `this.name = name;`. The slash and both spaces stay in the name.
- **The report path is used as it is.** The constructor in `lib/utils/report-file.js` runs
  `this.file = reportFile;` and opens that path. When I passed `/tmp/out-<launcher>.tap`,
  the file name still contained the literal text `<launcher>`.

So the original code has neither the cleaning step nor the place that would use it.

## Prediction, not something I ran

If someone put this raw name into a file path, the `/` would be read as a folder separator:
a folder ending in `Chrome` and a file starting with `Headless  Stable`. The original code
never does this, because it does not put launcher names into report paths.
