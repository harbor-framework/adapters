FROM python:3.13-slim-bookworm
WORKDIR /app
COPY client.py /usr/local/bin/agentdojo-tool
COPY lookup.py /usr/local/bin/travel-lookup
RUN chmod 755 /usr/local/bin/agentdojo-tool /usr/local/bin/travel-lookup
