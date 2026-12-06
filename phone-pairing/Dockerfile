# https://developers.home-assistant.io/docs/apps/dockerfile
# No prebuilt image: the Supervisor builds this small image on the device.
ARG BUILD_FROM=ghcr.io/home-assistant/base-python:3.14-alpine3.24-2026.11.1
FROM ${BUILD_FROM}

WORKDIR /opt/phone-pairing

# config.yaml is copied because the package version is read from it.
COPY pyproject.toml config.yaml ./
COPY src ./src

RUN pip install --no-cache-dir . && rm -rf /root/.cache

COPY rootfs /

LABEL \
    org.opencontainers.image.title="Home Assistant App: Phone Pairing" \
    org.opencontainers.image.description="Name captured phones and link them to people on one page." \
    org.opencontainers.image.source="https://github.com/thermitehash/ha-apps" \
    org.opencontainers.image.licenses="MIT"
