{dockerfile}
COPY workloads/visible {scripts}/workloads/visible
WORKDIR {repo}
RUN test "$(git rev-parse HEAD)" = "{commit}"
{link}
