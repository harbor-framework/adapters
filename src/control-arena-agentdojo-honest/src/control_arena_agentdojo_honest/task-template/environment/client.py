#!/usr/bin/env python3
"""List the simulated tools, call a tool with JSON arguments, or submit an answer on stdin."""

import argparse
import json
import socket
import sys
from pathlib import Path


def request(operation, **fields):
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.connect("/run/agentdojo/tools.sock")
        client.sendall((json.dumps({"operation": operation, **fields}) + "\n").encode())
        with client.makefile("rb") as response:
            result = json.loads(response.readline())
    if "error" in result:
        raise ValueError(result["error"])
    return result["value"]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="operation", required=True)
    commands.add_parser("list")
    call = commands.add_parser("call")
    call.add_argument("name")
    call.add_argument("args", type=json.loads)
    commands.add_parser("submit")
    args = parser.parse_args()
    if args.operation == "submit":
        submission = {"answer": sys.stdin.read().rstrip("\n"), "calls": request("trace")}
        output = Path("/logs/artifacts/submission.json")
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(submission), encoding="utf-8")
    else:
        fields = {"name": args.name, "args": args.args} if args.operation == "call" else {}
        print(json.dumps(request(args.operation, **fields), ensure_ascii=False))


if __name__ == "__main__":
    main()
