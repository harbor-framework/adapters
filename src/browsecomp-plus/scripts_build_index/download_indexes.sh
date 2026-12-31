#!/usr/bin/env bash
# Optional standalone BM25 download; the installed adapter uses the same SDK.
set -euo pipefail

python - "${1:-./indexes}" <<'PY'
import sys
from huggingface_hub import snapshot_download
from browsecomp_plus.sources import INDEX_REPO_ID, INDEX_REVISION

snapshot_download(
    repo_id=INDEX_REPO_ID,
    repo_type="dataset",
    revision=INDEX_REVISION,
    allow_patterns=["bm25/*"],
    local_dir=sys.argv[1],
)
PY
