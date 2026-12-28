#!/bin/bash
# Run inside the generated task-0 image for each language, with the task
# mounted read-only at /task. See the README for the docker run command.
set -euo pipefail
cp -r /task/tests /tests
mkdir -p /logs/artifacts
submission=/logs/artifacts/submission
reward=/logs/verifier/reward.txt
read -r lang source < <(python3 -c '
import json
c = json.load(open("/tests/config.json"))
print(c["lang"], c["file"])
')

expect() {
    echo "$lang $1"
    bash /tests/test.sh
    [[ $(cat "$reward") == "$2" ]]
}

expect missing 0
cp "/task/environment$source" "$submission"
expect buggy 0
case "$lang" in
    js)
        sed -i '1i process.exit(0);' "$submission"
        expect early-exit 0
        sed -i '1c return;' "$submission"
        expect early-return 0
        sed -i '1c console.assert = () => {};' "$submission"
        expect replaced-assert 0
        ;;
    go)
        sed -i '/"testing"/a\    "os"' "$submission"
        sed -i '/^func HasCloseElements/i func init() { os.Exit(0) }' "$submission"
        expect early-exit 0
        ;;
    rust)
        sed -i '1i macro_rules! assert_eq { ($($arg:tt)*) => {} }' "$submission"
        expect shadowed-assert 0
        ;;
    cpp)
        sed -i '/^bool has_close_elements/a\    exit(0);' "$submission"
        expect early-exit 0
        ;;
    java)
        sed -i '/public boolean hasCloseElements/a\        System.exit(0);' "$submission"
        expect early-exit 0
        ;;
    python)
        sed -i '1i raise SystemExit(0)' "$submission"
        expect early-exit 0
        ;;
esac

bash /task/solution/solve.sh
cp "$source" "$submission"
expect oracle 1
echo 'invalid submission' > "$submission"
expect missing-tests 0

# An unexpected verifier failure must leave the trial unscored.
mv /tests/config.json /tests/config.bak
if bash /tests/test.sh; then exit 1; fi
[[ ! -e "$reward" && ! -e /logs/verifier/reward.json ]]
