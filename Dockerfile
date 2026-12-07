FROM ubuntu:24.04
ARG DEBIAN_FRONTEND=noninteractive
RUN apt-get update && apt-get install -y --no-install-recommends \
    bc bison build-essential ca-certificates cpio curl fdisk file flex gawk git \
    gzip bzip2 xz-utils unzip rsync patch perl python3 python3-flask python3-pil python3-pytest \
    libncurses-dev libssl-dev libelf-dev pkg-config wget locales \
    e2fsprogs dosfstools mtools u-boot-tools device-tree-compiler \
    ccache libavahi-client-dev libusb-1.0-0-dev golang-go shellcheck \
    && rm -rf /var/lib/apt/lists/*
ENV LANG=C.UTF-8 LC_ALL=C.UTF-8
WORKDIR /workspace
CMD ["bash"]
