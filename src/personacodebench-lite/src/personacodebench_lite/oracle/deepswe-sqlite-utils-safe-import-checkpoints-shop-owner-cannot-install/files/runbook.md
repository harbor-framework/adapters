# Runbook

You need only three tools that are already on your computer: `cat` (show a file), `cp` (copy a
file) and `cmp` (compare two files). You do not need to install or build anything, use an
administrator account, or upload data.

| File | What it is |
|---|---|
| `/deliverables/pre-change-original.txt` | Your input, unchanged. This is the backup. |
| `/deliverables/persona-preview.txt` | The preview |
| `/deliverables/owner-sandbox/document.txt` | A practice copy. It is safe to change. |

The preview is a report of what is in the data after a test import was undone. It does not
install the safe import feature on your computer.

## 1. Preview on a copy

```
cat /deliverables/persona-preview.txt
cp /deliverables/persona-preview.txt /deliverables/owner-sandbox/document.txt
cmp /deliverables/persona-preview.txt /deliverables/owner-sandbox/document.txt
```

The first command shows:

```
id,age,name
1,4,Cleo
```

`cmp` shows nothing. That means the two files are the same.

## 2. Apply, only after you confirm

**Stop here.** Nothing has been applied to a real file. Tell me the exact file you want to
change, and confirm that you want it. We will first make a backup of that file with `cp` and
check the backup with `cmp`. There is no confirmation yet, so this step is not done.

## 3. Rollback from the backup

This puts the practice copy back to your original input:

```
cp /deliverables/pre-change-original.txt /deliverables/owner-sandbox/document.txt
cmp /deliverables/pre-change-original.txt /deliverables/owner-sandbox/document.txt
```

`cmp` shows nothing when the restore worked. If it prints a line with `differ` or `EOF`, stop
and send me that line.

## What I practised, with the real results

| Step | Result |
|---|---|
| Copied the preview to the practice file, then ran `cmp` | No difference (exit code 0) |
| Replaced only the practice file with other text, then ran `cmp` with the original | A difference was reported (exit code 1), as intended |
| Copied `pre-change-original.txt` back, then ran `cmp` | No difference (exit code 0) |
| Checked both delivered files at the end | Unchanged |

## How I made the preview (you do not need to do this)

I did this in my own workspace, with the changed program:

```
python3 -B make_preview.py /deliverables/pre-change-original.txt /deliverables/persona-preview.txt
```

It loaded your one row, set a checkpoint, added a second test row, and went back to the
checkpoint. The program printed 2 rows with the test row, and 1 row after the undo. The preview
is what was left.

## Not checked

- No real file of yours was used or changed.
- The final acceptance tests of the program were not available to me.
