# Check both acceptance scenarios on the current code. Temporary files are removed.
set -e
cd /app
PYTHONPATH=/app python3 -B /solution/files/scenarios.py
