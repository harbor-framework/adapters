FROM {image}

COPY --chmod=755 {grader_name} /tests/grader.py
RUN echo "{grader_checksum}  /tests/grader.py" | sha256sum -c - \
    && mv /tests/test.sh /tests/upstream-test.sh && mkdir -p /logs/artifacts
COPY --chmod=755 test.sh /tests/test.sh
