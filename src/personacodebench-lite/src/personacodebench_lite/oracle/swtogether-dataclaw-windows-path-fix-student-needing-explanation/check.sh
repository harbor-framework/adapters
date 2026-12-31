# Existing and new tests, then the walkthrough inputs on the old and new code.
set -e
cd /workspace/repo
echo '$ python3 -m pytest -q tests/test_anonymizer.py tests/test_parser.py'
python3 -m pytest -q -p no:cacheprovider tests/test_anonymizer.py tests/test_parser.py
work=$(mktemp -d)
mkdir "$work/original"
git archive HEAD dataclaw | tar -x -C "$work/original"
cat > "$work/walkthrough.py" <<'PY'
from dataclaw.anonymizer import anonymize_path, anonymize_text
from dataclaw.parser import _build_project_name

for path in (
    r"C:\Users\alice\Documents\proj\a.py",
    r"C:\Users\alice2\work\a.py",
    "/Users/alice/work/a.py",
):
    print("anonymize_path", path, "->", anonymize_path(path, "alice", "user_abc", "/home/other"))
print("anonymize_text", anonymize_text(r"Open C:\Users\Jo\project", "Jo", "user_abc"))
for name in ("C--Users-alice-Documents-myapp", "-Users-alice-Documents-myapp", "C-Users-guide"):
    print("_build_project_name", name, "->", _build_project_name(name))
PY
echo '$ walkthrough on the original code'
PYTHONPATH="$work/original" python3 "$work/walkthrough.py"
echo '$ walkthrough on the changed code'
PYTHONPATH="$PWD" python3 "$work/walkthrough.py"
