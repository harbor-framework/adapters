#!/bin/bash
set -eu
cd /tests
python -B grade.py
test -s /logs/verifier/reward.txt
