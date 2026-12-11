#!/bin/bash
set -euo pipefail

readonly version=3.2.1
architecture=$(dpkg --print-architecture)
case "$architecture" in
    amd64) digest=21c7af6e505386dda0fa05e9eab5a8d288947f2e09ade8d7a48ff393ed08182d ;;
    arm64) digest=028ad4ed4f9fda17ff347ddfee8e77b8815e1ae560bdc7c1de246403e17ea2b2 ;;
    *) echo "Unsupported libjpeg-turbo architecture: $architecture" >&2; exit 1 ;;
esac

package=$(mktemp --suffix=.deb)
trap 'rm -f -- "$package"' EXIT
curl -fsSL --retry 3 -o "$package" \
    "https://github.com/libjpeg-turbo/libjpeg-turbo/releases/download/$version/libjpeg-turbo-official_${version}_${architecture}.deb"
printf '%s  %s\n' "$digest" "$package" | sha256sum --check
sudo dpkg --install "$package"
sudo ln -sfn /opt/libjpeg-turbo/bin/djpeg /usr/local/bin/djpeg
