FROM ubuntu:24.04
RUN apt-get update && DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends \
    build-essential cmake git gettext pkg-config ca-certificates \
    libsdl2-dev libsdl2-mixer-dev libfreetype-dev libfreeimage-dev libcurl4-openssl-dev \
    libvlc-dev libvlccore-dev libasound2-dev libpulse-dev libespeak-dev libgl-dev libglu1-mesa-dev \
    rapidjson-dev libpugixml-dev libudev-dev libfribidi-dev && rm -rf /var/lib/apt/lists/*
