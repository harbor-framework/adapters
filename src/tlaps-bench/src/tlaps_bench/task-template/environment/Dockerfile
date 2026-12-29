# syntax=docker/dockerfile:1
# Only the checker, tools and public hints reach the final stage. No proof archive
# or original source specification is available to the agent.
ARG TARGETARCH
ARG TOOL_PLATFORM=linux/amd64
ARG UBUNTU=ubuntu:24.04@sha256:541f4bc68ba6724c7bbf055e3f8e9fd1be134f690a5521a22e7904249ed82f09

FROM python:3.12-slim-bookworm@sha256:632b142d1919e68b62ff253ce73cec78dc0ea7ae7809f096f50e36311ac3d0b2 AS checker
WORKDIR /build
RUN apt-get update && apt-get install -y --no-install-recommends binutils \
    && pip install --no-cache-dir pyinstaller==6.21.0
ADD --checksum=sha256:333ae9e9c2c2b35cd6be71a2ec505c19494dbb46353d9937e8e8238ab27de36f \
    https://codeload.github.com/specular-org/TLAPS-Bench/tar.gz/39b334f93981b359da8388a7422cc736f26368f6 /tmp/bench.tar.gz
RUN tar -xzf /tmp/bench.tar.gz --strip-components=1 \
    && echo 'BUILD_VERSION = "39b334f93981b359da8388a7422cc736f26368f6"' > src/common/_build_version.py \
    && pyinstaller --onefile --name check_proof_bin --paths src/common --paths src \
         --collect-submodules tlacheck --collect-submodules tlacore src/common/check_proof.py

FROM ${UBUNTU} AS base
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        ca-certificates curl git python3 python3-pip default-jdk-headless \
        libstdc++6 libgmp10 make ripgrep \
    && rm -rf /var/lib/apt/lists/*

# Upstream publishes a Linux x86-64 distribution only. On Arm, compile
# the OCaml tools from that exact commit. Dune in Noble supports the build
# with the language declaration set to 3.14. No OCaml sources are patched.
FROM ${UBUNTU} AS tlapm-arm64
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
        build-essential ocaml ocaml-dune libcmdliner-ocaml-dev libdune-ocaml-dev libppx-inline-test-ocaml-dev \
        libppx-assert-ocaml-dev libppx-deriving-ocaml-dev libzip-ocaml-dev libsexplib-ocaml-dev \
        libppx-hash-ocaml-dev libppx-enumerate-ocaml-dev libjane-street-headers-ocaml-dev
ADD --checksum=sha256:e28a7c4d2e012d9f4b55b06f20a42ef6a495cd251fc337e98755aec3460ab119 \
    https://codeload.github.com/tlaplus/tlapm/tar.gz/7824dab55e0c346e913404d59d0bbdeebce73cc1 /tmp/tlapm.tgz
WORKDIR /build
RUN tar -xzf /tmp/tlapm.tgz --strip-components=1 \
    && sed -i '1s/3.15/3.14/; 1a (version 7824dab)' dune-project \
    && dune build --profile release -j 4 src/tlapm.exe translate/main.exe deps/zenon/zenon \
    && mkdir /native && cd _build/default \
    && cp src/tlapm.exe /native/tlapm && cp translate/main.exe /native/translate \
    && cp deps/zenon/zenon /native/zenon && strip /native/*

# On Arm, emulating Z3 can exhaust individual proof-step deadlines. Compile
# the same release specified by TLAPM's deps/z3/Makefile. GCC 13 requires
# explicit standard headers for this release. The sources stay unchanged.
FROM ${UBUNTU} AS z3-arm64
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends build-essential python3 python3-setuptools
ADD --checksum=sha256:c9fd04b9b33be74fffaac3ec2bc2c320d1a4cc32e395203c55126b12a14ff3f4 \
    https://codeload.github.com/Z3Prover/z3/tar.gz/refs/tags/z3-4.8.9 /tmp/z3.tgz
WORKDIR /build
RUN tar -xzf /tmp/z3.tgz --strip-components=1 \
    && CXXFLAGS="-include cstdint -include limits -include stdexcept -include string" python3 scripts/mk_make.py \
    && nice -n 15 make -C build -j 3 z3 \
    && strip build/z3 && build/z3 -version

# Emulate the remaining x86 backends without host binfmt registration.
FROM --platform=${TOOL_PLATFORM} ${UBUNTU} AS x86
FROM base AS runtime-arm64
COPY --from=tlapm-arm64 /native/ /opt/native/
COPY --from=z3-arm64 /build/build/z3 /opt/native/z3
COPY --from=x86 /usr/lib/x86_64-linux-gnu/ /usr/lib/x86_64-linux-gnu/
RUN apt-get update && apt-get install -y --no-install-recommends qemu-user \
    && rm -rf /var/lib/apt/lists/* \
    && mkdir -p /lib64 && ln -s /usr/lib/x86_64-linux-gnu/ld-linux-x86-64.so.2 /lib64/
# Reduce garbage collection while parsing large modules with Noble's OCaml.
ENV OCAMLRUNPARAM=s=4M,i=32M,o=200

FROM base AS runtime-amd64
FROM runtime-${TARGETARCH} AS tools
COPY --from=checker /build/config/ /opt/tlaps-bench/config/
COPY --from=checker /build/scripts/install_proof_libraries.py /opt/tlaps-bench/scripts/
COPY --from=checker /build/src/common/__init__.py /build/src/common/active_clock.py \
    /build/src/common/proof_libraries.py /build/src/common/proof_from_scratch_module.py \
    /build/src/common/task_contract.py /build/src/common/tla_modules.py \
    /build/src/common/verification_budget.py /build/src/common/verification_toolchain.py \
    /opt/tlaps-bench/src/common/
COPY --from=checker /build/src/evaluator/__init__.py /build/src/evaluator/proof_module_result.py /opt/tlaps-bench/src/evaluator/
COPY --from=checker /build/src/dataset/sany-dump /opt/sany/src/dataset/sany-dump
COPY --from=checker /build/dist/check_proof_bin /usr/local/bin/check_proof_bin
RUN --mount=type=cache,target=/tmp/downloads,sharing=locked \
    --mount=type=bind,source=install-tools.sh,target=/tmp/install-tools.sh \
    bash /tmp/install-tools.sh
COPY --from=checker /build/src/evaluator/backends/codex_proof_check.py /opt/codex_proof_check.py
RUN pip install --no-cache-dir --break-system-packages mcp==1.30.0
ENV SANY_RUN_SH=/opt/sany/src/dataset/sany-dump/run.sh \
    TLAPS_LIB=/opt/proof-libraries/tlapm COMMUNITY_LIB=/opt/proof-libraries/community \
    TLAPS_IN_CONTAINER=1 TLAPS_BENCHMARK_DIR=/benchmark TLAPS_CANONICAL_REPLAY_REQUIRED=1 \
    TLAPS_PROOF_LIBRARY_CATALOG=/benchmark/proof-library-catalog.json \
    PATH=/opt/tlapm/bin:${PATH}
WORKDIR /workspace
COPY --from=checker /build/skills/ .agents/skills/
RUN ln -s .agents .claude && ln -s .agents .github \
    && useradd -ms /bin/bash prover && chmod 1777 /workspace \
    && git config --system --add safe.directory /workspace

FROM tools
COPY task/ /benchmark/
RUN cp /opt/proof-libraries/proof-library-catalog.json /benchmark/ \
    && cp /benchmark/*.tla /benchmark/proof-library-catalog.json . \
    && chmod -R a-w /benchmark && chmod 0444 *.tla proof-library-catalog.json \
    && chmod 0644 "@TARGET@" \
    && git init -q && git add . \
    && git -c user.name=TLAPS-Bench -c user.email=tlaps-bench@localhost commit -qm 'Canonical inputs' \
    && chown -R prover:prover .git "@TARGET@"
ENV TLAPS_CHECK_TIMEOUT=@TIMEOUT@ \
    TLAPS_VERIFICATION_POLICY='@POLICY@'
