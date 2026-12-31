FROM fso:judge
WORKDIR /workspace
COPY . /tests/
RUN chmod +x /tests/test.sh && mkdir -p /logs/verifier
