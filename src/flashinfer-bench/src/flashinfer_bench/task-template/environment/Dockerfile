FROM pytorch/pytorch:2.8.0-cuda12.9-cudnn9-devel@sha256:cf5aa3f7045a68c10d80f546746591c5ccae6a33729e5e32625ff76bd2c036fe
RUN apt-get update && apt-get install -y --no-install-recommends git build-essential ca-certificates && rm -rf /var/lib/apt/lists/*
RUN git init /opt/flashinfer-bench && cd /opt/flashinfer-bench \
    && git remote add origin https://github.com/flashinfer-ai/flashinfer-bench.git \
    && git fetch --depth 1 origin @@UPSTREAM_REVISION@@ \
    && git checkout --detach FETCH_HEAD \
    && git submodule update --init --recursive --depth 1
# Editable install retains bundled eval_config.yaml, which upstream's wheel does not declare.
# flashinfer-cubin, torchao, and DeepGEMM cover all 95 released baselines offline.
RUN pip install --no-cache-dir 'flashinfer-python==0.6.4' 'flashinfer-cubin==0.6.4' \
    'torchao==0.13.0' 'ninja==1.13.0' 'openai==3.50.0' \
    'pydantic==2.14.3' 'safetensors==0.6.2' 'apache-tvm-ffi==0.1.6' \
    'docstring-parser==0.16' 'pyyaml==6.0.3' \
    && pip install --no-deps -e /opt/flashinfer-bench
RUN git init /opt/deep-gemm && cd /opt/deep-gemm \
    && git remote add origin https://github.com/deepseek-ai/DeepGEMM.git \
    && git fetch --depth 1 origin @@DEEP_GEMM_REVISION@@ \
    && git checkout --detach FETCH_HEAD \
    && git submodule update --init --recursive --depth 1 \
    && CUDA_HOME="${CUDA_HOME:-/usr/local/cuda}" DG_FORCE_BUILD=1 DG_USE_LOCAL_VERSION=0 \
       pip install --no-cache-dir --no-build-isolation --no-deps . \
    && rm -rf /opt/deep-gemm
WORKDIR /workspace
COPY data /workspace/data
COPY manifest.json /workspace/manifest.json
COPY runtime /opt/adapter-runtime
# Inputs are pinned, verified once into /opt/flashinfer-tensors, and symlinked into /workspace/data.
RUN python /opt/adapter-runtime/assets.py /workspace/data /workspace/manifest.json /opt/flashinfer-tensors
