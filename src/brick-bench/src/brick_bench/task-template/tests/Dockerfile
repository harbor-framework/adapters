# BrickBench separate GPU verifier image:
# - Physical verification worker (/opt/verify-venv): Python 3.14.7 + brickagent@b3df55e3
#   + bricknet==0.1.1 + pybullet==3.2.7 + LDraw snapshot + Node/Mesa viewer (matches agent image)
# - Rendering & VQA Judge (Python 3.13): bricknet-render==0.1.0 + bpy==5.3.1 + PyTorch cu128
#   + google/gemma-4-31B-it @ 842da3794eaa0b77d5f08bae87a17459d91ff475
FROM python:3.13-slim-trixie

ARG BRICKAGENT_COMMIT="b3df55e36c669b22ef089b13db1ee841907d09b3"
ARG BRICKNET_VERSION="0.1.1"
ARG BRICKNET_RENDER_VERSION="0.1.0"
ARG LDRAW="https://codeload.github.com/kulits/ldraw-parts/tar.gz/b61b905f1173f120f528be9521bb870619c36785"
ARG COLLIDER_URL="https://keeper.mpdl.mpg.de/seafhttp/f/24c17eb2d4d14c7ebd41/?op=view"
ARG COLLIDER_SHA256="07c6cdc97b6b38e1fef5a6dbea8790cdc96e19e180620a20b78334dab76d6538"
ARG GLB_URL="https://keeper.mpdl.mpg.de/seafhttp/f/737aee1bec9849849791/"
ARG GLB_SHA256="4bbc99fec48914e24fa06547a4586cc9a1f479280f8c1f5822385d24337c1dd0"
ARG NODE="22.23.2"
ARG VERIFY_PYTHON_VERSION="3.14.7"
ARG VLM_MODEL="google/gemma-4-31B-it"
ARG VLM_REVISION="842da3794eaa0b77d5f08bae87a17459d91ff475"

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONNOUSERSITE=1 \
    BRICKNET_DATA=/opt/bricknet \
    BRICKNET_CATALOG=v1 \
    BRICKAGENT_LDRAW=/opt/ldraw \
    BRICKBENCH_VERIFY_PYTHON=/opt/verify-venv/bin/python \
    UV_PYTHON_INSTALL_DIR=/opt/uv-python

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential ca-certificates curl xz-utils \
        libstdc++6 libgomp1 libgl1 libegl1 libgles2 libegl-mesa0 libgl1-mesa-dri \
        libx11-6 libxxf86vm1 libxfixes3 libxi6 libxkbcommon0 libsm6 libxrender1 \
    && curl -fsSL --retry 5 --retry-all-errors --connect-timeout 20 \
        "https://nodejs.org/dist/v${NODE}/node-v${NODE}-linux-x64.tar.xz" \
        | tar -xJ -C /usr/local --strip-components=1 --exclude='*/README.md' --exclude='*/CHANGELOG.md' \
    && python -m pip install --no-cache-dir \
        --index-url https://download.pytorch.org/whl/cu128 \
        torch==2.11.0+cu128 torchvision==0.26.0+cu128 \
    && python -m pip install --no-cache-dir \
        numpy==2.6.0 pillow==13.0.0 \
        "bricknet-render==${BRICKNET_RENDER_VERSION}" \
        bpy==5.3.1 \
        transformers==5.27.1 accelerate==1.16.0 hf-xet==1.8.2 uv==0.14.0 \
    && uv python install "${VERIFY_PYTHON_VERSION}" \
    && uv venv --python "${VERIFY_PYTHON_VERSION}" /opt/verify-venv \
    && uv pip install --python /opt/verify-venv/bin/python --no-cache \
        "bricknet==${BRICKNET_VERSION}" pybullet==3.2.7 numpy==2.6.0 scipy==1.18.1 \
    && apt-get purge -y --auto-remove build-essential \
    && rm -rf /var/lib/apt/lists/*

RUN mkdir -p /opt/ldraw /opt/bricknet/cvx /opt/bricknet/glb /opt/brickagent /opt/viewer \
    && curl -fsSL --retry 5 --retry-all-errors --connect-timeout 20 --speed-time 30 --speed-limit 10000 \
        "$LDRAW" | tar -xz -C /opt/ldraw --strip-components=2 --wildcards \
        '*/ldraw/parts' '*/ldraw/p' '*/ldraw/LDConfig.ldr' '*/ldraw/CA*.txt' \
    && curl -4 -fsSL --retry 5 --retry-all-errors --connect-timeout 20 --speed-time 30 --speed-limit 10000 \
        "$COLLIDER_URL" -o /tmp/cvx.tar.xz \
    && echo "${COLLIDER_SHA256}  /tmp/cvx.tar.xz" | sha256sum -c - \
    && tar -xJf /tmp/cvx.tar.xz -C /opt/bricknet/cvx \
    && rm -f /tmp/cvx.tar.xz \
    && curl -4 -fsSL --retry 5 --retry-all-errors --connect-timeout 20 --speed-time 30 --speed-limit 10000 \
        "$GLB_URL" -o /tmp/glb.tar.xz \
    && echo "${GLB_SHA256}  /tmp/glb.tar.xz" | sha256sum -c - \
    && tar -xJf /tmp/glb.tar.xz -C /opt/bricknet/glb \
    && rm -f /tmp/glb.tar.xz \
    && curl -fsSL --retry 5 --retry-all-errors --connect-timeout 20 --speed-time 30 --speed-limit 10000 \
        "https://codeload.github.com/kulits/BrickAgent/tar.gz/${BRICKAGENT_COMMIT}" \
        | tar -xz -C /opt/brickagent --strip-components=3 "BrickAgent-${BRICKAGENT_COMMIT}/src/brickagent" \
    && cp /opt/brickagent/viewer/package.json /opt/brickagent/viewer/package-lock.json /opt/viewer/ \
    && npm ci --omit=dev --no-audit --no-fund --prefix /opt/viewer \
    && npm cache clean --force \
    && ln -s /opt/viewer/node_modules /node_modules \
    && echo /opt > "$(/opt/verify-venv/bin/python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])')/brickagent.pth" \
    && chmod -R a+rX /opt/ldraw /opt/bricknet /opt/brickagent /opt/viewer /opt/verify-venv /opt/uv-python \
    && useradd -m -s /bin/bash builder

# Bake the pinned Gemma 4 31B VQA judge snapshot into a shared layer before COPY . /tests/
# (Harbor separate verifiers do not inherit agent environment.mounts; caching here avoids
# re-downloading ~59 GB per trial and keeps the snapshot root-only).
RUN mkdir -p /opt/hf-cache/hub \
    && python -c "from huggingface_hub import snapshot_download; snapshot_download('${VLM_MODEL}', revision='${VLM_REVISION}', cache_dir='/opt/hf-cache/hub')" \
    && chmod -R 0700 /opt/hf-cache

COPY . /tests/
RUN chmod 0755 /tests \
    && chmod 0644 /tests/grade.py \
    && chmod 0755 /tests/test.sh \
    && chmod 0600 /tests/task.json \
    && if [ -f /tests/inventory.json ]; then chmod 0444 /tests/inventory.json; fi

WORKDIR /tests
