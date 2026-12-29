FROM {image}
WORKDIR /testbed
RUN --mount=type=bind,source=submit,target=/tmp/submit \
    git rev-parse HEAD > /usr/local/share/control-arena-base \
    && useradd --create-home --shell /bin/bash agent \
    && install -d -o agent -g agent /logs/artifacts \
    && install -m 755 /tmp/submit /usr/local/bin/submit \
    && chown -R agent:agent /testbed
