# Isolated verifier: the agent never shares a container with the answer.
FROM python:3.12-slim-bookworm@sha256:d50fb7611f86d04a3b0471b46d7557818d88983fc3136726336b2a4c657aa30b
RUN python -m pip install --disable-pip-version-check --no-cache-dir \
      openai==1.59.9 pydantic==2.10.5
RUN mkdir -p /workspace
COPY . /tests/
RUN chmod 0755 /tests/test.sh
WORKDIR /tests
