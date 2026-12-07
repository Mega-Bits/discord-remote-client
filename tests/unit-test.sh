#!/usr/bin/env bash
# Runs the gateway's unit tests with the Python and aiohttp versions of a web image.
#   tests/unit-test.sh IMAGE
set -Eeuo pipefail

image="${1:?usage: $0 WEB_IMAGE}"
cd "$(dirname "${BASH_SOURCE[0]}")/../web"

# The sources are streamed in, so the tests always run against this checkout.
tar -c gateway tests static |
    docker run --rm -i -e PYTHONDONTWRITEBYTECODE=1 --entrypoint sh "$image" -c \
        'mkdir -p /tmp/src && tar -x -C /tmp/src && cd /tmp/src && exec python3 -m unittest discover -s tests -v'
