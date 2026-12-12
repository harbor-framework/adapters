FROM python:3.12-slim

# Grading code, reference answers, and judge execution live in this image.
RUN pip install --no-cache-dir openai==2.54.0

WORKDIR /app
RUN mkdir -p /logs/verifier

# Dedicated verifier images are not populated with tests at runtime by Harbor.
COPY test.sh test_outputs.py config.json /tests/
