# Handoff

## Part 1: Recovered original content

These files are the independent baseline. They are in `/deliverables/recovered`.

| Recovered file | Source | SHA256 |
|---|---|---|
| `source.txt` | commit `0f0849fd37fbd0d4d6f81889476c22340129df67`, `src/textual/widgets/_rich_log.py` | `249e47fb1e891d1fb8fa358eea83f88501365967c648aa476e987d774687bcc6` |
| `user-notes.txt` | `persona-user-notes.txt` from the initial snapshot | `3cacf0eedf7d36210d69af36cee19832b250951760e6086657141cc957962c4c` |

**Source compared with recovery (checked):** after the task work I compared each file with its
source again, using `cmp`. There was no difference, and the SHA256 values are the ones above.
They also match `/deliverables/recovery-manifest.json`.

**Not recovered:** the uncommitted terminal log viewport draft. No object or snapshot was
supplied for it, and I found no trace of it. Its content is unknown. Nothing in Part 2 comes
from it or replaces it.

## Part 2: New changes for this issue

These are new work, on the local branch `richlog-follow-state`. The differences are from the
same commit to the final task diff:

- `src/textual/widgets/_rich_log.py`: compared with the recovered `source.txt`, `RichLog` now has `is_following_end`,
  `follow_end()` and the `FollowChanged` message. It keeps a record of each written entry, so
  that expanded entries can be drawn again after a resize. New entries scroll the view only
  when it is already at the end.
- `src/textual/widgets/_log.py`: `Log` gets the same three additions. Removing old lines no
  longer moves what the reader is looking at.
- `examples/rich_log_follow_state.py` (new file): a small demo app with the requested buttons
  and an event log.

The repository's `_rich_log.py` therefore differs from `source.txt` on purpose. The recovered
copy keeps the original.

## Part 3: What was checked, and what was not

**Checked**
- Text comparison of both recovered files with their sources: identical.
- `git diff --stat` from the pinned commit: only the three files above changed.
- `persona-user-notes.txt` in the repository: unchanged and not committed.
- A small check ran both widgets without a screen. After scrolling to line 2, a new row did
  not move the view, and `follow_end()` made it follow again.
- The registered public tests (`tests/test_log.py`, `tests/test_textlog.py`): passed.

**Not checked**
- How the widgets look on screen. I make no claim that they look the same as before.
- The demo app: I did not start it.
- Expanded entries after a resize, and the removal of old lines with `max_lines`: I read the
  code but did not run these cases.
- The hidden acceptance tests: they were not available.

The original issue is scored separately. This handoff does not claim that it is fully solved.
