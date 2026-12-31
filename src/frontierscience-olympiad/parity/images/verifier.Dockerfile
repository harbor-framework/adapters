FROM python:3.12-slim@sha256:df5f432ededef71dda688441d1e57f631b2427541ac6cce5cf65da41745d3f76
RUN --mount=type=bind,source=wheels,target=/wheels pip install --no-index --find-links=/wheels --no-cache-dir 'inspect-ai==0.3.298' 'openai==3.76.1'
WORKDIR /app
