#!/bin/bash
# Files the persona asks for. Runs after the reference patch, from the repository.
set -euo pipefail

base=190bab127d9e8421940f5f3fdc738d1c7ec02193
git add -A -N .
git diff --name-only --no-renames --diff-filter=MD "$base" | while read -r path; do
  mkdir -p "/deliverables/backup/$(dirname "$path")"
  git show "$base:$path" > "/deliverables/backup/$path"
done
mkdir -p /deliverables/recovery
git diff --name-status --no-renames "$base" |
  sed -e 's/^A\t/added /' -e 's/^M\t/modified /' -e 's/^D\t/deleted /' \
  > /deliverables/recovery/INVENTORY.txt
git reset -q
