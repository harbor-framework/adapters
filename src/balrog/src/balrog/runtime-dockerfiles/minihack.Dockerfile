FROM python:3.10-slim-bookworm@sha256:5be5aaecb962a41567bc8041f1e9e3432cb085b037fe057f9a562630b2e4b370
RUN rm -f /etc/apt/sources.list.d/debian.sources && printf '%s\n' 'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/20261117T040000Z/ bookworm main' > /etc/apt/sources.list && apt-get update && apt-get install -y --no-install-recommends gcc libc6-dev
COPY nethack_calendar.c /build/nethack_calendar.c
RUN cc -O2 -shared -fPIC -o /build/nethack_calendar.so /build/nethack_calendar.c -ldl

FROM python:3.10-slim-bookworm@sha256:5be5aaecb962a41567bc8041f1e9e3432cb085b037fe057f9a562630b2e4b370
ENV PYTHONUNBUFFERED=1 PYTHONPATH=/opt/balrog PYTHONHASHSEED=0 SDL_VIDEODRIVER=dummy PYGAME_HIDE_SUPPORT_PROMPT=1
COPY requirements-game.lock apt-game.lock runtime-lock.json runtime_guard.py /opt/
RUN python /opt/runtime_guard.py apt && python /opt/runtime_guard.py python \
    && rm -rf /var/lib/apt/lists/*
COPY vendor/ /tmp/vendor/
RUN python /opt/runtime_guard.py sources
RUN mkdir /opt/balrog /opt/minihack && tar -xzf /tmp/vendor/balrog.tar.gz -C /opt/balrog \
    && tar -xzf /tmp/vendor/minihack.tar.gz -C /opt/minihack \
    && sed -i 's/\r$//' /opt/minihack/minihack/scripts/*.sh \
    && python -m pip install --no-cache-dir --no-deps --no-build-isolation /opt/minihack \
    && mkdir -p /usr/local/lib/python3.10/site-packages/minihack/dat/boxoban-levels-master \
    && echo "286b1c6955f9cc55946dcf023dde96136a937512bc2503741af37eacf2a47c27  /usr/local/lib/python3.10/site-packages/minihack/envs/boxohack.py" | sha256sum -c - \
    && if [ -f /tmp/vendor/boxoban.tar.gz ]; then tar -xzf /tmp/vendor/boxoban.tar.gz -C /usr/local/lib/python3.10/site-packages/minihack/dat/boxoban-levels-master; fi \
    && rm -rf /tmp/vendor && python /opt/runtime_guard.py verify \
    && python -m pip freeze --all > /opt/runtime-requirements.txt \
    && useradd --create-home --uid 1000 game
WORKDIR /app
COPY game_server.py export_result.py episode.json /app/
RUN mkdir -p /var/lib/balrog && chown game:game /var/lib/balrog
COPY --from=0 /build/nethack_calendar.so /opt/nethack_calendar.so
ENV TZ=UTC LD_PRELOAD=/opt/nethack_calendar.so
USER game
CMD ["python", "game_server.py", "--episode", "/app/episode.json"]
