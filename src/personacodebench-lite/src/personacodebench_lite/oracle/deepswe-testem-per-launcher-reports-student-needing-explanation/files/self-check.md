# Self-check

## Question 1: predict the result

What does `Launcher.sanitizeLauncherName('Fire*fox\t (Beta)')` return? The `\t` is a tab,
and one space follows it. Write down the text after each of the two `replace` calls.

## Question 2: find the error

A classmate swaps the pattern in the second `replace` of `sanitizeName` in `lib/launcher.js`:

```js
return name.replace(/[\/\\:*?"<>|()]/g, '_').replace(/\s/g, '_');
```

Which rule of the task does this break? Name the exact place, and give an input that shows it.

---

## Answers

### Answer 1

`'Fire_fox__Beta_'`

The current code is:

```js
return name.replace(/[\/\\:*?"<>|()]/g, '_').replace(/\s+/g, '_');
```

1. After the first `replace`: `'Fire_fox\t _Beta_'`. The `*`, `(` and `)` each become `_`.
2. After the second `replace`: the tab and the space are one run, so they become one `_`.
   It stands next to the `_` that replaced `(`, which gives two underscores in a row.

I ran this input on the current code, and it gave this result.

### Answer 2

The error is in the second pattern: `/\s/g` has lost its `+`. The task says that
**consecutive whitespace becomes one underscore**. Without `+`, every space is replaced
separately.

An input that shows it is `'My  Browser'`, with two spaces. The current code has `/\s+/g`, so
it gives `'My_Browser'`. The changed line would give `'My__Browser'`. This answer is a
prediction from reading the code; I did not run the changed line.
