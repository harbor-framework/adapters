# The media stage holds the video. The agent image receives only the frames.
FROM python:3.12-slim-bookworm@sha256:d50fb7611f86d04a3b0471b46d7557818d88983fc3136726336b2a4c657aa30b AS media
RUN python -m pip install --disable-pip-version-check --no-cache-dir \
      numpy==2.2.2 opencv-python-headless==4.11.0.86
WORKDIR /media
COPY fetch_video.py extract_frames.py video.json {video_file}./
RUN python fetch_video.py video.json video.mp4 \
    && python extract_frames.py video.mp4 frames --frames {frames}

FROM python:3.12-slim-bookworm@sha256:d50fb7611f86d04a3b0471b46d7557818d88983fc3136726336b2a4c657aa30b
RUN apt-get update \
    && apt-get install -y --no-install-recommends bash ca-certificates curl git \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /workspace
COPY --from=media /media/frames /workspace/frames
