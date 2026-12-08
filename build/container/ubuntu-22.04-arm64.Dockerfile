# Optional arm64 build environment for operators running on amd64.
#
# The project does not build, select, or enter this image. The digest pins the
# Ubuntu 22.04 arm64 base observed on 2026-12-08.
FROM --platform=linux/arm64 \
    ubuntu@sha256:b000e69a50ff940390233025e7a337fb8469b509e2334fa4d018ac30f3e18cdb

ARG APT_MIRROR=http://ports.ubuntu.com/ubuntu-ports
ENV DEBIAN_FRONTEND=noninteractive

RUN sed -i \
        "s|http://ports.ubuntu.com/ubuntu-ports|${APT_MIRROR}|g" \
        /etc/apt/sources.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends \
        build-essential \
        ca-certificates \
        curl \
        debhelper \
        dpkg-dev \
        file \
        generate-ninja \
        git \
        libprotoc-dev \
        lintian \
        ninja-build \
        pandoc \
        pkg-config \
        protobuf-compiler \
        python3 \
        systemd \
        unzip \
        xz-utils \
        zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
