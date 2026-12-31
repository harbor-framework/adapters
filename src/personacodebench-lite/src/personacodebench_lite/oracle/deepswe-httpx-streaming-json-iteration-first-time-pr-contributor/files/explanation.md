# Why `iter_json()` works now: case `json-iteration-v1`

## Old behavior (actually run on the original commit)

The first call in the example, `r.iter_json()`, stopped with
`AttributeError: 'Response' object has no attribute 'iter_json'`. The rest of the
example never ran. `Response` in `httpx/_models.py` had `iter_bytes`, `iter_text`,
`iter_lines` and `iter_raw`, but nothing that returned parsed JSON values.

## What changed

- `httpx/_models.py`: new methods `Response.iter_json` and `Response.aiter_json`. Both
  call the new module. `aiter_bytes` now also closes its inner iterator when the caller
  stops early.
- `httpx/_json_stream.py` (new): `iter_json` and `aiter_json` check the content type,
  decode the bytes and pass the text to one of three parsers: `_JSONDocumentParser`,
  `_NDJSONParser` or `_JSONSeqParser`.
- `httpx/_types.py`: the type names `JSONScalar` and `JSONValue`.

## How the change causes each result (all four actually ran and passed)

1. **In-memory `[1,2]` gives `[1, 2]` twice.** `_json_stream_mode` maps
   `application/json` to the document parser, which yields each array element. The
   bytes come from `response.iter_bytes()`. For an in-memory response that reads the
   stored content, so a second call starts again.
2. **Streaming NDJSON gives two objects, and the response is closed.** The type
   `application/x-ndjson` selects `_NDJSONParser`, which parses one value per line. For
   a stream, `iter_bytes()` reads through the existing `iter_raw()`, which calls
   `self.close()` at the end. That is why `is_closed` is `True`.
3. **A second pass over the stream raises `StreamConsumed`.** `iter_raw()` already
   raises it when `is_stream_consumed` is set. The new code does not hide that error.
4. **`image/svg+json` raises `DecodingError`.** `_json_stream_mode` accepts `+json` only
   when the type starts with `application/`. Otherwise it returns `None`, and
   `iter_json` raises.

## What this case does not establish

- It does not run `aiter_json`, JSON text sequences, UTF-16/32 input, a `charset`
  parameter, or malformed input.
- It runs on Python 3.12 only. From reading the code, not from a run: `contextlib.aclosing`
  is used in `httpx/_models.py` and `httpx/_json_stream.py` and was added in Python 3.10,
  but `pyproject.toml` allows 3.9. I expect the async methods to fail there.
- It is one public example, not proof that every rule in the request is met.
