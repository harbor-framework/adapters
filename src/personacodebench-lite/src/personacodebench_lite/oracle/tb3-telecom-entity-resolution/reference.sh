#!/bin/bash
set -euo pipefail

cd /solution
cp resolve_customers.py requirements.txt RESOLVER.md test_resolve_customers.py /app/
python3 /app/resolve_customers.py
python3 -m unittest discover -s /app -p test_resolve_customers.py
