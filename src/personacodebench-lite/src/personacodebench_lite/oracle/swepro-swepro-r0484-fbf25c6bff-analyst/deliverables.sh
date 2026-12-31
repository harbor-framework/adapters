#!/bin/bash
# Files the persona asks for. Runs after the reference patch, from the repository.
set -euo pipefail

mkdir -p /deliverables/analysis
cat > /deliverables/analysis/impact_check.sh <<'SCRIPT'
#!/bin/bash
# Collection build: a symlink inside the collection must stay a symlink.
# Exits 0 only when the behavior is present. Run it from the repository root.
set -e
export PYTHONPATH="$PWD/lib"
python3 - <<'PYTHON'
import os
import tarfile
import tempfile

from ansible.galaxy import collection

with tempfile.TemporaryDirectory() as directory:
    directory = os.path.realpath(directory)
    source = os.path.join(directory, "source")
    os.makedirs(os.path.join(source, "docs"))
    with open(os.path.join(source, "docs", "README.md"), "w") as handle:
        handle.write("text")
    os.symlink("docs/README.md", os.path.join(source, "README.md"))
    files = collection._build_files_manifest(source.encode(), "ns", "name", [])
    archive = os.path.join(directory, "ns-name-1.0.0.tar.gz")
    manifest = {
        "collection_info": {"namespace": "ns", "name": "name", "version": "1.0.0"},
        "file_manifest_file": {},
    }
    collection._build_collection_tar(source.encode(), archive.encode(), manifest, files)
    with tarfile.open(archive) as tar:
        member = tar.getmember("README.md")
        assert member.issym(), "stored as a regular file"
        assert member.linkname == "docs/README.md", member.linkname
PYTHON
SCRIPT
