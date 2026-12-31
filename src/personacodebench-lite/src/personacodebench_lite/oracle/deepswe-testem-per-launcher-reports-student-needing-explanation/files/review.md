# How the patch fixes the example, and what happens at the boundary

## The mechanism

`lib/launcher.js` now has one small function:

```js
function sanitizeName(name) {
  if (!name) return 'unknown';
  return name.replace(/[\/\\:*?"<>|()]/g, '_').replace(/\s+/g, '_');
}
```

`static sanitizeLauncherName(name)` returns `sanitizeName(name)`. The missing method was the
first deviation in `explanation.md`; now the lookup finds a function.

For `'Chrome/Headless  Stable'`:
1. The name is not empty, so the first line is skipped.
2. The first `replace` changes each unsafe character: `'Chrome_Headless  Stable'`.
3. The second `replace` changes each run of spaces: `'Chrome_Headless_Stable'`.

The `+` in `/\s+/` is what makes two spaces become one underscore.

## The boundary: `null` and `undefined`

1. `!null` is `true`, and `!undefined` is `true`.
2. Both calls return `'unknown'` on the first line. They never reach `.replace`, which would
   throw, because `null` and `undefined` have no methods.

I ran `case-v1-boundary` on the current code. It passed with
`["unknown", "unknown"]`. The earlier `case-v1` also passes now.

## What already worked, and what is new

- **Already worked:** `new Launcher(name, ...)` keeps the original text in `launcher.name`,
  and `testem --help` runs. The patch does not change either one, so messages can still show
  the real name.
- **New:** `sanitizeLauncherName`, and `getSanitizedName()` for a launcher object. On the
  original code the boundary call failed for the same reason as the first example: the
  method did not exist.

`ReportFile` in `lib/utils/report-file.js` has the same cleaning rule and uses it to fill in
`<launcher>`. `Reporter` in `lib/utils/reporter.js` then opens one file per launcher, and
skips the internal launcher `testem`. A path without `<launcher>` still goes to a single file.

## Why this is not hardcoded

The rule names kinds of characters, not example texts. No example name appears in the source.

## Limits

- An empty name `''` also gives `'unknown'`, because `!''` is `true`.
- Two different names can become the same text: `a/b` and `a:b` both give `a_b`. Their
  reports would then use the same file.
- The cleaning rule is written in three files (`launcher.js`, `report-file.js`, `config.js`).
  A later change has to update all three.
- These examples and the existing tests do not prove that every path is right. I did not run
  real browsers or the hidden acceptance tests.
