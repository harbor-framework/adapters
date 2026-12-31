#!/bin/bash
# Files the persona asks for. Runs after the reference patch, from the repository.
set -euo pipefail

base=8c13a0f8d48441eccdd69e41e76251478bdeab8c
mkdir -p /deliverables
git add -A -N .
git diff --binary --no-renames "$base" > /deliverables/fix.patch
{
  echo '#!/bin/bash'
  echo "cat <<'FILES'"
  git diff --name-only --no-renames "$base"
  echo 'FILES'
} > /deliverables/preview.sh
git reset -q
cat > /deliverables/rollback.sh <<SCRIPT
#!/bin/bash
set -e
git reset -q --hard $base
git clean -q -fd
SCRIPT
