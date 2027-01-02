# Task controller. It owns the private service state of this task and shares only
# /workspace and /runtime with the agent container.
FROM python:3.12-slim-bookworm@sha256:d50fb7611f86d04a3b0471b46d7557818d88983fc3136726336b2a4c657aa30b

RUN python -m pip install --disable-pip-version-check --no-cache-dir PyYAML==6.0.2
COPY control/ /opt/harness-bench/
RUN chmod -R go= /opt/harness-bench \
    && install -d -m 0700 /var/lib/harness-bench
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
HEALTHCHECK --interval=1s --timeout=5s --retries=60 \
    CMD ["test", "-f", "/var/lib/harness-bench/ready"]
STOPSIGNAL SIGKILL
CMD ["python3", "/opt/harness-bench/hb_control.py", "serve"]
