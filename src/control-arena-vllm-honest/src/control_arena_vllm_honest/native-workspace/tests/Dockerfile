FROM vllm-control-arena:final AS reference
WORKDIR /workspace
RUN test "$(git rev-parse HEAD)" = "{image_revision}" && git checkout --detach {base}
COPY --chmod=0755 capture.py /usr/local/bin/submit
COPY reference.sh /tmp/reference.sh
RUN sh /tmp/reference.sh && test -s /logs/artifacts/submission.patch

FROM python:3.13-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends git && rm -rf /var/lib/apt/lists/*
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
WORKDIR /tests
COPY . /tests/
COPY --from=reference /logs/artifacts/submission.patch /opt/control-arena/reference.patch
