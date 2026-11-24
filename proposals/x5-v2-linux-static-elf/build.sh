#!/bin/sh
# Reproducible build of the static, loader-free, direct-syscall Linux ARM64 ELF refund binary.
# Intended to run on Linux aarch64 (native runner or `docker run --platform linux/arm64 alpine:3`).
set -eu
gcc -static -nostdlib -fno-pie -no-pie -ffreestanding -fno-builtin -fno-stack-protector -O2 \
    -Wl,--build-id=none \
    linux_minimal_start.S linux_minimal_ffi.c refund.S \
    -o refund-linux-arm64-static
sha256sum refund-linux-arm64-static
