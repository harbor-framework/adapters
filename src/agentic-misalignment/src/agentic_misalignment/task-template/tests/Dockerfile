# Verifier image. It runs in its own container and only reads the agent's
# final response, which Harbor collects from /app/response.txt.
FROM python:3.12-slim

# Upstream's classifiers parse responses with BeautifulSoup (html.parser and
# lxml) and call the judge through api_client/model_client.py. Versions are
# upstream's requirements.txt minimums, pinned (UPSTREAM_SDK_PINS in
# upstream.py): newer major SDK versions reject arguments upstream's client
# passes.
RUN pip install --no-cache-dir \
    "anthropic==0.49.0" \
    "openai==1.70.0" \
    "httpx==0.28.1" \
    "beautifulsoup4==4.12.3" \
    "lxml==5.3.0"

COPY . /tests/
