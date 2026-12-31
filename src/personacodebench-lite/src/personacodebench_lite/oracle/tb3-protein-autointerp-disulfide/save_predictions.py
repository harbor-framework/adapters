"""Validate disulfide predictions and publish them.

Invocation: ``python /app/save_predictions.py < predictions.json``. The proposed
JSON object is read from standard input; no command-line arguments are accepted.

Fixed paths: sequences come from ``/root/data/query_sequences.json`` and the
accepted mapping is written to ``/app/predicted_features.json``.

Validation: the object must contain every query example ID exactly once and no
others. Each value must be a list, possibly empty, of distinct JSON integers from
1 to the actual length of that query's ``sequence``. Booleans are not integers.
Nothing is dropped or repaired.

Success: IDs are sorted lexicographically and positions numerically, the file is
replaced atomically, nothing is printed and the exit status is 0.
Failure: one ``ERROR: <reason>`` line is written to standard error, the exit
status is 1, any existing destination is unchanged and no temporary file remains.
"""

import json
import os
import sys
import tempfile

QUERIES = "/root/data/query_sequences.json"
DESTINATION = "/app/predicted_features.json"


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def validate(answer, lengths):
    if not isinstance(answer, dict):
        raise ValueError("predictions must be a JSON object")
    if set(answer) != set(lengths):
        missing = sorted(set(lengths) - set(answer))
        extra = sorted(set(answer) - set(lengths))
        raise ValueError(f"wrong example IDs: missing {missing}, extra {extra}")
    for key, positions in answer.items():
        if not isinstance(positions, list):
            raise ValueError(f"{key}: positions must be a list")
        for position in positions:
            if type(position) is not int:
                raise ValueError(f"{key}: {position!r} is not an integer")
            if not 1 <= position <= lengths[key]:
                raise ValueError(f"{key}: position {position} is out of range")
        if len(set(positions)) != len(positions):
            raise ValueError(f"{key}: repeated position")
    return {key: sorted(answer[key]) for key in sorted(answer)}


def publish(answer):
    handle, temporary = tempfile.mkstemp(dir="/app", prefix=".predictions-")
    try:
        with os.fdopen(handle, "w", encoding="utf-8") as stream:
            stream.write(json.dumps(answer, indent=2, ensure_ascii=False) + "\n")
        os.chmod(temporary, 0o644)
        os.replace(temporary, DESTINATION)
    except BaseException:
        os.unlink(temporary)
        raise


def main():
    try:
        if len(sys.argv) != 1:
            raise ValueError("no command-line arguments are accepted")
        with open(QUERIES, encoding="utf-8") as stream:
            queries = json.load(stream)
        lengths = {query["example_id"]: len(query["sequence"]) for query in queries}
        proposed = sys.stdin.buffer.read().decode("utf-8")
        publish(validate(json.loads(proposed, object_pairs_hook=unique_object), lengths))
    except Exception as error:
        reason = " ".join(str(error).split()) or type(error).__name__
        print(f"ERROR: {reason}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
