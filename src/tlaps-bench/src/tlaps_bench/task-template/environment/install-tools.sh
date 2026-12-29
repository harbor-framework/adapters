#!/bin/bash
# Install the same toolchain and audited library snapshots as docker/base.Dockerfile.
set -euo pipefail
cd /opt/tlaps-bench
export PYTHONPATH=/opt/tlaps-bench/src
toolchain() {
    python3 -m common.verification_toolchain "$@"
}
for tool in tlapm sany; do
    url=$(toolchain value "$tool" url --platform linux-x86_64)
    cache=/tmp/downloads/$(toolchain value "$tool" sha256 --platform linux-x86_64)
    if [[ ! -f "$cache" ]]; then
        curl --retry 3 -fsSL "$url" -o "$cache.tmp"
        toolchain verify-artifact "$tool" "$cache.tmp" --platform linux-x86_64
        mv "$cache.tmp" "$cache"
    fi
    toolchain verify-artifact "$tool" "$cache" --platform linux-x86_64
    if [[ "$tool" == tlapm ]]; then
        tar --no-same-owner -xzf "$cache" -C /opt/
        rm -f /opt/tlapm/bin/tlapm_lsp
    else
        mkdir -p /opt/sany/lib
        cp "$cache" /opt/sany/lib/tla2tools.jar
    fi
done
if [[ "$(uname -m)" == aarch64 ]]; then
    bin=/opt/tlapm/lib/tlapm/backends/bin
    mv /opt/native/tlapm /opt/native/translate /opt/tlapm/bin/
    mv /opt/native/zenon /opt/native/z3 "$bin/"
    cp /opt/tlapm/bin/translate "$bin/ptl_to_trp"
    rmdir /opt/native
    /opt/tlapm/bin/tlapm --version | grep -Fx 7824dab
    "$bin/z3" -version | grep -Fx 'Z3 version 4.8.9 - 64 bit'
    "$bin/zenon" -v | grep -F 'zenon version 0.8.4 [a268]'
    isa=/opt/tlapm/lib/tlapm/backends/Isabelle
    for file in "$bin/ls4" "$isa"/contrib/polyml-*/x86_64*-linux/poly; do
        mv "$file" "$file.x86_64"
        printf '#!/bin/sh\nexec /usr/bin/qemu-x86_64 "%s.x86_64" "$@"\n' "$file" > "$file"
        chmod +x "$file"
    done
    ln -s /usr/lib/jvm/default-java "$isa"/contrib/jdk-21.0.6/arm64-linux
    ln -s x86_64_32-linux "$isa"/contrib/polyml-5.9.1/arm64_32-linux
    ln -s polyml-5.9.1_x86_64_32-linux "$isa"/heaps/polyml-5.9.1_arm64_32-linux
    # Isabelle expects native libraries in platform directories. Both JARs
    # already contain the matching Arm libraries in the locked distribution.
    python3 - "$isa/contrib" <<'PY'
from pathlib import Path
import sys
from zipfile import ZipFile

for component, jar, member in (
    ("zstd-jni-*", "*.jar", "linux/aarch64/libzstd-jni-1.5.6-8.so"),
    ("sqlite-*", "lib/sqlite-jdbc-*.jar", "org/sqlite/native/Linux/aarch64/libsqlitejdbc.so"),
):
    root = next(Path(sys.argv[1]).glob(component))
    target = root / "arm64-linux" / Path(member).name
    target.parent.mkdir(exist_ok=True)
    with ZipFile(next(root.glob(jar))) as archive:
        target.write_bytes(archive.read(member))
PY

    # The standalone checker has no Linux Arm entry in its platform lock.
    # Supply a content identity for --check-session as evaluator.runner does.
    # The checker still hashes its executable, all libraries and all inputs.
    digest=$(sha256sum config/verification-toolchain.json /opt/sany/lib/tla2tools.jar \
        /opt/tlapm/bin/{tlapm,translate} "$bin"/* /usr/bin/qemu-x86_64 \
        "$isa"/contrib/polyml-*/x86_64*-linux/poly.x86_64 | sha256sum | cut -d' ' -f1)
    mv /usr/local/bin/check_proof_bin /opt/tlaps-bench/check_proof_bin
    cat > /usr/local/bin/check_proof_bin <<EOF
#!/bin/sh
export TLAPS_VERIFICATION_TOOLCHAIN='{"platform":"linux-arm64","toolchain":"$digest"}'
exec /opt/tlaps-bench/check_proof_bin "\$@"
EOF
    chmod 0755 /usr/local/bin/check_proof_bin
else
    toolchain write-tlapm-marker /opt/tlapm/bin/tlapm /opt/tlapm/.tlaps-bench-toolchain.json --platform linux-x86_64
fi
python3 scripts/install_proof_libraries.py install --root /opt/proof-libraries
python3 - <<'PY'
from pathlib import Path
from common.proof_libraries import scan_official_libraries

root = Path("/opt/proof-libraries")
catalog = scan_official_libraries(tlapm_library=root / "tlapm", community_library=root / "community")
(root / "proof-library-catalog.json").write_bytes(catalog.to_bytes())
PY
cp -r /opt/proof-libraries/community /opt/sany/lib/community
bash /opt/sany/src/dataset/sany-dump/build.sh
chmod -R a-w /opt/sany /opt/proof-libraries

cache=/tmp/downloads/apalache-0.58.3.tgz
if [[ ! -f "$cache" ]]; then
    curl --retry 3 -fsSL https://github.com/apalache-mc/apalache/releases/download/v0.58.3/apalache-0.58.3.tgz -o "$cache.tmp"
    mv "$cache.tmp" "$cache"
fi
echo "ba622db9538aebf942cc7a7815f942a6b2b419012707e16dfdc25a73ff95d0a5  $cache" | sha256sum -c -
tar --no-same-owner -xzf "$cache" -C /opt/
mv /opt/apalache-0.58.3 /opt/apalache
chmod -R go-w /opt/tlapm /opt/apalache
ln -s /opt/apalache/bin/apalache-mc /usr/local/bin/apalache-mc
