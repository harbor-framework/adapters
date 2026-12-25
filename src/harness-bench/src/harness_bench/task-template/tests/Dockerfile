# Verifier image. The toolchain below is docker/grader/Dockerfile from the pinned
# Harness-Bench commit; only the task package is added on top of it.
FROM quay.io/prometheus/alertmanager:v0.32.1@sha256:51a825c2a40acc3e338fdd00d622e01ec090f72be2b3ea46be0839cd47a4d286 AS alertmanager

FROM python:3.10-bookworm@sha256:be77ec026cf35f6adf5f4f02015d50b7aadaac98659a02be1fc8ce18c396f652

USER root
RUN test "$(git --version)" = "git version 2.39.5"
COPY requirements.lock /opt/harnessbench/requirements.lock
RUN python3 -m pip install \
      --no-cache-dir \
      --only-binary=:all: \
      --require-hashes \
      --requirement /opt/harnessbench/requirements.lock \
    && python3 -c 'import yaml; assert yaml.__version__ == "6.0.2"'
COPY --from=alertmanager /bin/amtool /usr/local/bin/amtool
RUN /usr/local/bin/amtool --version 2>&1 | grep -F "version 0.32.1"

ENV PLAYWRIGHT_BROWSERS_PATH=/ms-playwright
RUN python3 -m pip install --no-cache-dir playwright==1.48.0 \
    && python3 -m playwright install --with-deps chromium \
    && chmod -R a+rX /ms-playwright
{extra_packages}
COPY harnessbench/ /opt/harnessbench/
COPY identity/ /opt/harness-bench-identity/
COPY hidden/ /hidden/
COPY hb_verify.py config.json test.sh /tests/
RUN chmod -R a=rX /opt/harnessbench /opt/harness-bench-identity /hidden \
    && chmod 0700 /tests \
    && chmod 0755 /tests/test.sh \
    && install -d -m 0755 /workspace /runtime /grader-control \
    && install -d -m 0700 /var/lib/harness-bench
WORKDIR /workspace
