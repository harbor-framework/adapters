FROM bigcodebench/bigcodebench-evaluate@sha256:1327bddf60be9bc241648c59e6060cac4ca50248a0588ab735cd0200b17cc8c2
USER root
ENTRYPOINT []
COPY --from=ghcr.io/astral-sh/uv:0.9.3 /uv /usr/local/bin/uv
ENV UV_PYTHON_INSTALL_DIR=/opt/controller-python
COPY requirements.txt /tmp/requirements.txt
RUN uv venv --managed-python --python 3.13.7 /opt/controller \
    && uv pip install --no-cache --python /opt/controller/bin/python -r /tmp/requirements.txt
WORKDIR /tests
COPY . /tests/
