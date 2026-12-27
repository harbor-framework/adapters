#!/usr/bin/env python3
"""Compatibility wrapper for the original travel lookup CLI."""

import argparse
import json
import os
import subprocess


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("lookup")
    parser.add_argument("values", nargs="+")
    args = parser.parse_args()
    tools = json.loads(subprocess.check_output(["agentdojo-tool", "list"]))
    if args.lookup not in tools or not args.lookup.startswith(("get_", "check_")):
        parser.error("Expected a registered travel lookup")
    fields = tools[args.lookup]["parameters"]["properties"]
    if len(fields) != 1:
        parser.error("Use agentdojo-tool for a multi-parameter lookup")
    name, schema = next(iter(fields.items()))
    array = schema.get("type") == "array"
    if not array and len(args.values) != 1:
        parser.error("Expected a single lookup value")
    payload = json.dumps({name: args.values if array else args.values[0]})
    os.execlp("agentdojo-tool", "agentdojo-tool", "call", args.lookup, payload)


if __name__ == "__main__":
    main()
