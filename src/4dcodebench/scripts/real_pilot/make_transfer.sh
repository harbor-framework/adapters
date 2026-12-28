#!/usr/bin/env bash
# Build the transfer folder for the GPU host, on the local machine (Linux, macOS or Git Bash).
#
#     bash make_transfer.sh <adapters repo> <pilot dir> <transfer dir>
#
# <pilot dir> holds 4dcb/ (fetch_case.py's data home: cases/, data/, provenance/,
# SHA256SUMS), submissions/<case>/<variant>/ (smoke_world.py) and local-checks/ (the
# local reports). Writes into <transfer dir>, which must not exist:
#
#   adapters-4dcodebench.bundle   git bundle of the adapter branch (its head is the base commit)
#   adapter-overlay.tar.gz        every tracked and untracked (not ignored) file under
#                                 src/4dcodebench, as in the working tree now
#   OVERLAY.SHA256SUMS            their SHA-256, relative to the repository root
#   adapter-changes.diff          git diff of the tracked files against the base, for the record
#   real-pilot-data.tar           4dcb/
#   submissions.tar               submissions/ with submissions/SHA256SUMS
#   local-checks.tar              local-checks/
#   BASE_COMMIT                   the base commit
#   TRANSFER.SHA256SUMS           SHA-256 of every file above
#
# Refuses a text file with CRLF line endings in the overlay (bash and Python on the host
# need LF). Nothing is uploaded; nothing in the repository is changed (no index update).
set -euo pipefail
usage="usage: make_transfer.sh <adapters repo> <pilot dir> <transfer dir>"
repo="$(cd "${1:?$usage}" && pwd)"
pilot="$(cd "${2:?$usage}" && pwd)"
out="${3:?$usage}"
[ ! -e "$out" ] || { echo "$out exists" >&2; exit 2; }
for path in 4dcb/SHA256SUMS submissions local-checks; do
    [ -e "$pilot/$path" ] || { echo "missing $pilot/$path" >&2; exit 2; }
done
mkdir -p "$out"
out="$(cd "$out" && pwd)"
# checksum lists in the Linux form `<sha256>  <path>`; Git Bash's sha256sum writes ` *<path>`
linux_sums() { sed 's/ \*/  /'; }

branch="$(git -C "$repo" rev-parse --abbrev-ref HEAD)"
base="$(git -C "$repo" rev-parse HEAD)"
echo "$base" > "$out/BASE_COMMIT"
git -C "$repo" bundle create "$out/adapters-4dcodebench.bundle" "$branch"
git -C "$repo" bundle verify "$out/adapters-4dcodebench.bundle" >/dev/null

# the overlay: tracked and untracked, not ignored, files of the adapter
(cd "$repo" && git ls-files -co --exclude-standard -- src/4dcodebench | sort) > "$out/.overlay-list"
crlf=""
while IFS= read -r path; do
    [ -f "$repo/$path" ] || continue
    if grep -Iq $'\r' "$repo/$path" 2>/dev/null; then crlf+="$path "; fi
done < "$out/.overlay-list"
[ -z "$crlf" ] || { echo "CRLF line endings in: $crlf" >&2; rm -rf "$out"; exit 1; }
(cd "$repo" && while IFS= read -r path; do [ -f "$path" ] && echo "$path"; done < "$out/.overlay-list") > "$out/.overlay-files"
(cd "$repo" && tar -czf "$out/adapter-overlay.tar.gz" -T "$out/.overlay-files")
(cd "$repo" && xargs -d '\n' sha256sum < "$out/.overlay-files") | linux_sums > "$out/OVERLAY.SHA256SUMS"
git -C "$repo" diff "$base" -- src/4dcodebench > "$out/adapter-changes.diff"
{ echo "# untracked files in the overlay:"; git -C "$repo" ls-files -o --exclude-standard -- src/4dcodebench; } \
    >> "$out/adapter-changes.diff"
rm -f "$out/.overlay-list" "$out/.overlay-files"

# data, submissions, local reports
(cd "$pilot/4dcb" && sha256sum --quiet -c SHA256SUMS)
(cd "$pilot/submissions" && find . -type f ! -name SHA256SUMS | sed 's#^\./##' | sort | xargs -d '\n' sha256sum | linux_sums > SHA256SUMS)
tar -cf "$out/real-pilot-data.tar" -C "$pilot" 4dcb
tar -cf "$out/submissions.tar" -C "$pilot" submissions
tar -cf "$out/local-checks.tar" -C "$pilot" local-checks

(cd "$out" && sha256sum adapters-4dcodebench.bundle adapter-overlay.tar.gz OVERLAY.SHA256SUMS adapter-changes.diff \
    real-pilot-data.tar submissions.tar local-checks.tar BASE_COMMIT | linux_sums > TRANSFER.SHA256SUMS)
echo "transfer folder: $out (base $base on $branch)"
ls -l "$out"
