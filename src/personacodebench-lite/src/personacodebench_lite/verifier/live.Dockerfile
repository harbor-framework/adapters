# The unmodified task image plus a Python for the grader. Some task images have
# no Python of their own.
FROM --platform=linux/amd64 ghcr.io/astral-sh/uv:0.9.22 AS uv

FROM --platform=linux/amd64 {{image}}
COPY --from=uv /uv /opt/pcb-verifier/uv
RUN export UV_PYTHON_INSTALL_DIR=/opt/pcb-verifier/python \
    && /opt/pcb-verifier/uv venv --python 3.12 /opt/pcb-verifier/venv \
    && /opt/pcb-verifier/uv pip install --python /opt/pcb-verifier/venv/bin/python jsonschema==4.23.0
COPY . /tests
WORKDIR /testbed
