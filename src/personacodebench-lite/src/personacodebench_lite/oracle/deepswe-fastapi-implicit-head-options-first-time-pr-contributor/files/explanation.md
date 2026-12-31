# Why HEAD works on a GET route now: case `case-v1`

## Old behavior (actually run on the original commit)

`GET /items/7` worked. `HEAD /items/7` returned status 405, "method not allowed". A FastAPI GET
route accepted only the method GET, and no other route matched the request.

## What changed

- `fastapi/routing.py`: `APIRouter` now adds a hidden HEAD route for a GET route. The main parts are
  `_resolve_auto_head`, `_sync_implicit_routes_for_path`, `_create_implicit_head_route` and
  `_without_response_body`. OPTIONS works in a similar way, but is off by default.
- `fastapi/applications.py`: passes `auto_head` and `auto_options` from the app to the router.
- `fastapi/middleware/methods.py` (new) and `fastapi/middleware/__init__.py`: the counting middleware.
  This case does not use it.

## How the change causes the result (actually run: passed)

1. When the GET route is added, `_sync_implicit_routes_for_path` looks at all routes with that path.
   There is no HEAD route, and `auto_head` was not set, so the default "on" applies.
2. `_create_implicit_head_route` builds a second route with the same function, dependencies and
   status code, but with the method HEAD. It is left out of the API documentation.
3. `HEAD /items/7` matches this route. The dependency runs once and sets `X-Probe: dependency`. The
   function runs too, so the status is 202 and the headers are the same as for GET.
4. `_without_response_body` sits around the route. It passes the status and headers on unchanged,
   and replaces every body part with empty bytes. That is why no body bytes are sent.

## What this case does not establish

- It uses one route on the app, with both settings left out. It does not test the order of settings
  between route, `include_router` and router, or OPTIONS.
- The function still runs for HEAD, so a slow GET is also a slow HEAD. This follows from the code;
  I did not measure it.
