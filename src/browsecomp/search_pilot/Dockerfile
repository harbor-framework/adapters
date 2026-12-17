FROM node:22-bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends python3 ripgrep ca-certificates \
    && rm -rf /var/lib/apt/lists/* \
    && npm install -g @openai/codex@0.154.0 \
    && test "$(codex --version)" = "codex-cli 0.154.0"
WORKDIR /app
