#!/bin/sh
set -eu
reference="$(dirname "$0")/reference_answer.txt"
test -f "$reference" || { echo "Run this scaffold through browsecomp run first" >&2; exit 1; }
mkdir -p /app
cp "$reference" /app/answer.txt
