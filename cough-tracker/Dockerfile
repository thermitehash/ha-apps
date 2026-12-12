# https://developers.home-assistant.io/docs/apps/dockerfile
# No prebuilt image: the Supervisor builds this image on the device.
# Debian (glibc), not Alpine: the LiteRT (TensorFlow Lite) runtime ships
# manylinux wheels only.
ARG BUILD_FROM=ghcr.io/home-assistant/base-debian:trixie-2026.11.1
FROM ${BUILD_FROM}

# YAMNet sound classifier (Apache-2.0, Google), float32 TFLite, 4.1 MB.
# Pinned by checksum; the build fails if the file ever changes.
ARG YAMNET_URL=https://storage.googleapis.com/mediapipe-models/audio_classifier/yamnet/float32/1/yamnet.tflite
ARG YAMNET_SHA256=4d8b4a53282dc83ef04e3e7dbc4fbc98082e34e44ed798e16c3a0cdd4c584faf

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ffmpeg python3 python3-venv ca-certificates curl \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /opt/cough-tracker

RUN mkdir -p /opt/models \
    && curl -fsSL -o /opt/models/yamnet.tflite "${YAMNET_URL}" \
    && echo "${YAMNET_SHA256}  /opt/models/yamnet.tflite" | sha256sum -c -

# config.yaml is copied because the package version is read from it.
COPY pyproject.toml config.yaml ./
COPY src ./src
# The dashboard card, registered inline by the app at start (card_install.py).
COPY dashboards/cough-graph-card.js ./cough-graph-card.js

RUN python3 -m venv /opt/venv \
    && /opt/venv/bin/pip install --no-cache-dir ".[model]" \
    && rm -rf /root/.cache

COPY rootfs /

LABEL \
    org.opencontainers.image.title="Home Assistant App: Cough Tracker" \
    org.opencontainers.image.description="Count coughs from a camera microphone, on device, counts only." \
    org.opencontainers.image.source="https://github.com/thermitehash/ha-apps" \
    org.opencontainers.image.licenses="MIT"
