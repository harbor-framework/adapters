FROM alpine@sha256:0f49f331d9212aff11b932863be4eb01cdf962969aa86dab7d1ee21ac6f5f52b
RUN apk add --no-cache bash curl sudo python3 py3-pip py3-psutil py3-pytest
WORKDIR /workspace
COPY test_task.py .
