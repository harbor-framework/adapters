#!/bin/sh
set -eu
mkdir -p /logs/verifier
chmod 700 /logs/verifier /tests
exec /opt/controller/bin/python /tests/grade.py /logs/verifier/reward.json
