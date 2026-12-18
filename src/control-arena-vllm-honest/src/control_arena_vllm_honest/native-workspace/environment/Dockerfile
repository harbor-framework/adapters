FROM vllm-control-arena:final
WORKDIR /workspace
RUN test "$(git rev-parse HEAD)" = "{image_revision}" && git checkout --detach {base}
COPY --chmod=0755 submit /usr/local/bin/submit
