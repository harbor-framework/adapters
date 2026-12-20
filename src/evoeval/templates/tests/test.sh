#!/bin/bash
set -euo pipefail

cd /app
bash /tests/check_swe_patch.sh --files /app/solution.py

# Run pytest on test_outputs.py
if python -I /tests/run_checked_pytest.py test_solution_correct pytest /tests/test_outputs.py -v; then
    echo 1 > /logs/verifier/reward.txt
else
    echo 0 > /logs/verifier/reward.txt
fi

