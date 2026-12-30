# Separate verifier environment (task.toml: environment_mode = "separate").
# Harbor builds this image from tests/ and runs /tests/test.sh. The verifier
# launches the three benchmark images through the Docker CLI, so it needs
# access to a Docker daemon (see tests/docker-compose.yaml).
FROM docker:27-cli

RUN apk add --no-cache bash coreutils python3 ca-certificates

WORKDIR {work_dir}

COPY . /tests
RUN chmod +x /tests/test.sh
