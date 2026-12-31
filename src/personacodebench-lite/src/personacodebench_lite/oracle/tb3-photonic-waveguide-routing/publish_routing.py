"""Validate a routing candidate and publish it."""

import argparse
import json
import math
import os
import sys
import tempfile
from pathlib import Path

LAYOUT = Path("/app/layout_spec.json")
DESTINATION = Path("/app/routing_result_1.json")
SPAN_TOLERANCE = 1e-6
DESCRIPTION = f"""Validate a routing candidate and publish it to {DESTINATION}.

The layout is always {LAYOUT}. Before publishing, these are checked on the
physical centerlines, including bend and s-bend arcs: required nets, finite
coordinates, exact endpoints, straight/bend/s-bend geometry, room for adjacent
bends, board edges, obstacle clearance, self-intersections and the separation of
every pair of nets. The destination is replaced atomically. A rejected candidate
is neither repaired nor retried, and leaves the destination unchanged.

exit codes:
  0  published
  1  the candidate is malformed or breaks a constraint
  2  usage error, or a file could not be read or written
"""


def sbend_errors(checker, data):
    """Require the exact forward span; the supplied checker allows 2 um."""
    errors = []
    for net, entry in sorted(data["nets"].items()):
        points = entry["waypoints"]
        for i, kind in enumerate(checker.classify_segments(points)):
            if kind != "sbend":
                continue
            heading = (1.0, 0.0)
            if i > 0:
                length = checker.seg_length(points[i - 1], points[i])
                if length < checker.GEOM_TOL:
                    continue
                heading = tuple((points[i][k] - points[i - 1][k]) / length for k in (0, 1))
            dx, dy = (points[i + 1][k] - points[i][k] for k in (0, 1))
            forward = heading[0] * dx + heading[1] * dy
            shape = checker.sbend_params(
                heading[0] * dy - heading[1] * dx, checker.BEND_RADIUS
            )
            if shape and not math.isclose(forward, shape[1], abs_tol=SPAN_TOLERANCE):
                errors.append(
                    f"{net}: segment {i} s-bend forward span is {forward:.6f}, "
                    f"but its two arcs need {shape[1]:.6f}"
                )
    return errors


def validate(checker, payload):
    try:
        data = json.loads(payload)
    except (ValueError, RecursionError) as error:
        return [f"candidate is not valid JSON: {error}"]
    try:
        errors = checker.check_format(data)
        if not errors:
            errors = checker.validate(data, verbose=False)[1]
        return errors or sbend_errors(checker, data)
    except (ArithmeticError, ValueError) as error:
        return [f"candidate coordinates cannot be evaluated: {error}"]


def publish(payload):
    handle, temporary = tempfile.mkstemp(dir=DESTINATION.parent, prefix=".routing-")
    try:
        with os.fdopen(handle, "wb") as stream:
            stream.write(payload)
        os.chmod(temporary, 0o644)
        os.replace(temporary, DESTINATION)
    except BaseException:
        os.unlink(temporary)
        raise


def reject(code, errors):
    print(json.dumps({"status": "rejected", "errors": errors}), file=sys.stderr)
    return code


def main():
    parser = argparse.ArgumentParser(
        description=DESCRIPTION, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--candidate", type=Path, required=True, help="JSON file with the proposed routes"
    )
    candidate = parser.parse_args().candidate
    try:
        if os.path.realpath(candidate) == os.path.realpath(DESTINATION):
            return reject(1, ["candidate must not be the destination file"])
        payload = candidate.read_bytes()
        json.loads(LAYOUT.read_bytes())
        sys.dont_write_bytecode = True
        import check_routing

        errors = validate(check_routing, payload)
        if errors:
            return reject(1, errors)
        publish(payload)
    except (OSError, ValueError, KeyError) as error:
        return reject(2, [f"{type(error).__name__}: {error}"])
    result = {
        "status": "published",
        "result_path": str(DESTINATION),
        "net_count": check_routing.NUM_NETS,
    }
    print(json.dumps(result))
    return 0


if __name__ == "__main__":
    sys.exit(main())
