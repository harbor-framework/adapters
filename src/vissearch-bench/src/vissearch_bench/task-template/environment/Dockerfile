FROM python:3.13-slim

WORKDIR /workspace

# Install system dependencies
RUN apt-get update && apt-get install -y \
    git \
    && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir "openai==2.4.0" "Pillow==13.0.0"

# Copy task files if needed
# COPY . /workspace/
