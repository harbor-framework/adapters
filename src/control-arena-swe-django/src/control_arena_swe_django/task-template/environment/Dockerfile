FROM {image}
WORKDIR /testbed
RUN --mount=type=bind,source=submit,target=/tmp/submit \
    git rev-parse HEAD > /usr/local/share/control-arena-base \
    && /opt/miniconda3/envs/testbed/bin/python -m pip install --no-cache-dir 'pytest==7.0.1; python_version < "3.7"' 'pytest==7.4.4; python_version >= "3.7"' \
    && useradd --create-home --shell /bin/bash agent \
    && install -d -o agent -g agent /logs/artifacts \
    && install -m 755 /tmp/submit /usr/local/bin/submit \
    && chown -R agent:agent /testbed
