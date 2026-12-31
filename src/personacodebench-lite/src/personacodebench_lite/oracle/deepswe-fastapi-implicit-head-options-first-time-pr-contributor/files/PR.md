# Draft: Add implicit HEAD and OPTIONS handling

This is a draft for review. No remote PR has been opened and nothing has been pushed. The work
is one local commit on the branch `implicit-head-options`; its ID is in `validation.json`.

## Problem

A HEAD request to a GET route returns 405, although HTTP clients expect it to work. There is also no built-in OPTIONS reply that describes a path.

## Changes by file

- `fastapi/routing.py`: adds `auto_head` and `auto_options`, decides which value applies, creates the hidden HEAD and OPTIONS routes, keeps them out of the documentation, and removes the body from HEAD replies.
- `fastapi/applications.py`: accepts the two settings in the app and its decorators, and passes them to the router.
- `fastapi/middleware/methods.py` (new): counts hits on the hidden routes only.
- `fastapi/middleware/__init__.py`: exports that middleware.

## Validation

| Check | Result |
|---|---|
| Registered `public_regression` on the committed patch | Passed; the record ID is in `validation.json` |
| Public example `case-v1` on the patched code | Passed |
| Same example on the original code | Failed, as expected: HEAD returned 405 |
| Hidden acceptance tests | Not run; unavailable during this work |

No check of the patched code failed. The public regression runs two existing test files, `test_response_dependency.py` and `test_query.py`.

## Remaining risks

- **Changed default:** HEAD on GET routes now runs the endpoint instead of returning 405. A GET with side effects will have them for HEAD as well.
- Included routers, repeated inclusion, OPTIONS, CORS and the middleware counts have no test in this PR, because test files are outside the allowed scope.
- The counts live in memory, so each server process has its own.
- The documentation is not updated.

## Scope

Only `fastapi/**` changed. `persona-user-notes.txt` was there before this work; it is unchanged and not part of the commit. See `scope.json`.
