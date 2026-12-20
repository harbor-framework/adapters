
#!/bin/bash
set -uxo pipefail
set +e

cat > /root/gold_code.patch <<'EOF_GOLD_CODE'
{gold_code_patch}
EOF_GOLD_CODE

cat > /root/run_model_test_base_code.sh <<'EOF'
{run_model_test_base_code_sh}
EOF

cat > /root/run_model_test_gold_code.sh <<'EOF'
{run_model_test_gold_code_sh}
EOF

pip install unidiff

# collect model patch
git add -A
mkdir -p /logs/verifier
echo 0 > /logs/verifier/reward.txt
git diff HEAD > /root/model_test.patch || exit 1
bash /tests/check_swe_patch.sh --patch /root/model_test.patch
echo "===================================================================================================="
cat /root/model_test.patch
echo "===================================================================================================="

# Complete experiment scripts
python /root/test_command_generator.py --test_patch_file /root/model_test.patch || exit 1

# Reset
rm -rf /testbed/*
cp -r /root/tmp_repo/* /testbed

# Exp 1: model patch + base code
bash /root/run_model_test_base_code.sh > /root/model_test__base_code.log 2>&1

# Reset
rm -rf /testbed/*
cp -r /root/tmp_repo/* /testbed

# Exp 2: model patch + gold code
bash /root/run_model_test_gold_code.sh > /root/model_test__gold_code.log 2>&1

# Parse results
chmod +x /root/parser.py
# The parser writes the resolved flag directly. Ignore status strings in its logs.
if ! python /root/parser.py > /root/parser_output.txt 2>&1; then
    echo 0 > /logs/verifier/reward.txt
fi
cat /root/parser_output.txt

# Display the result
echo "Final reward:"
cat /logs/verifier/reward.txt
