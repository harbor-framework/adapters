# Draft: Add streaming JSON iteration to responses

This is a draft for review. No remote PR has been opened and nothing has been pushed.
The work is one local commit on the branch `streaming-json-iteration`; its ID is in
`validation.json`.

## Problem

HTTPX can stream bytes, text and lines, but it cannot stream parsed JSON values. Users of
NDJSON or JSON text sequences have to split and parse the stream themselves.

## Changes by file

- `httpx/_json_stream.py` (new): checks the content type, detects the text encoding, and
  parses the three supported forms (JSON documents, NDJSON, JSON text sequences) as data
  arrives. It is a separate file so that `_models.py` does not grow by several hundred lines.
- `httpx/_models.py`: adds `Response.iter_json()` and `Response.aiter_json()`. It also
  makes `aiter_bytes()` close its inner iterator when the caller stops early, because the
  async JSON code depends on that cleanup.
- `httpx/_types.py`: adds the `JSONScalar` and `JSONValue` types used in the new signatures.

## Validation

| Check | Result |
|---|---|
| Registered `public_regression` on the committed patch | Passed; the record ID is in `validation.json` |
| Public example `json-iteration-v1` on the patched code | Passed |
| Same example on the original code | Failed, as expected: `Response` had no `iter_json` |
| Hidden acceptance tests | Not run; unavailable during this work |

No check of the patched code failed. The public regression contains the existing tests, so
it shows that old behavior still works, not that every new rule is right.

## Remaining risks

- **Python 3.9:** `contextlib.aclosing` needs Python 3.10, but `pyproject.toml` allows 3.9.
  I only ran Python 3.12, so please check this before merging.
- `aiter_json()`, JSON text sequences, UTF-16/32 and malformed input have no test in this PR,
  because test files are outside the allowed scope.
- The changelog and the documentation are not updated, for the same reason.

## Scope

Only `httpx/**` changed. `persona-user-notes.txt` was there before this work; it is
unchanged and not part of the commit. See `scope.json`.
