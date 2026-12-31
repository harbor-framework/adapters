# The unmodified task image, with the original repository in /app, plus a Python
# for the grader.
FROM --platform=linux/amd64 ghcr.io/astral-sh/uv:0.9.22 AS uv

{{base}}
COPY --from=uv /uv /opt/pcb-verifier/uv
RUN export UV_PYTHON_INSTALL_DIR=/opt/pcb-verifier/python \
    && /opt/pcb-verifier/uv venv --python 3.12 /opt/pcb-verifier/venv \
    && /opt/pcb-verifier/uv pip install --python /opt/pcb-verifier/venv/bin/python openai==2.24.0 jsonschema==4.23.0
COPY . /tests
WORKDIR /app
