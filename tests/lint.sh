#!/usr/bin/env bash
# Static checks. Every linter runs in a container, so only Docker is needed.
#
#   shell scripts     ShellCheck
#   Dockerfile        hadolint
#   GitHub workflows  actionlint (with ShellCheck for the run: scripts)
#   web client        JavaScript syntax check with Node.js
#   compose files     docker compose config (skipped without the compose plugin)
#
# Files are streamed into the containers with tar instead of bind mounts, which
# also works when the Docker daemon cannot see this directory (e.g. CI runners
# that talk to a remote or host daemon).
set -Eeuo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

# Pinned, so that a new linter release cannot break CI unexpectedly.
SHELLCHECK_IMAGE="${SHELLCHECK_IMAGE:-koalaman/shellcheck-alpine:v0.12.0}"
HADOLINT_IMAGE="${HADOLINT_IMAGE:-hadolint/hadolint:v2.16.0-alpine}"
ACTIONLINT_IMAGE="${ACTIONLINT_IMAGE:-rhysd/actionlint:1.7.12}"
NODE_IMAGE="${NODE_IMAGE:-node:22-alpine}"

failures=0

check() { # check <name> <command...>
    local name="$1"
    shift
    printf '==> %s\n' "$name"
    if "$@"; then
        printf '    ok\n'
    else
        printf '    FAILED\n'
        failures=$((failures + 1))
    fi
}

# in_container <image> <shell-command> <paths...>
in_container() {
    local image="$1" command="$2"
    shift 2
    tar -c "$@" | docker run --rm -i --entrypoint sh "$image" -c \
        "mkdir -p /tmp/src && tar -x -C /tmp/src && cd /tmp/src && $command"
}

shell_scripts=(
    rootfs/etc/xrdp/startwm.sh
    rootfs/usr/local/bin/entrypoint.sh
    rootfs/usr/local/bin/healthcheck
    rootfs/usr/local/bin/vesktop-show
    rootfs/usr/local/lib/discord-remote-client/common.sh
    rootfs/usr/local/libexec/discord-remote-client/Xorg
    tests/lint.sh
    tests/smoke-test.sh
    tests/unit-test.sh
)

check shellcheck in_container "$SHELLCHECK_IMAGE" \
    "shellcheck --external-sources --source-path=SCRIPTDIR ${shell_scripts[*]}" "${shell_scripts[@]}"

check hadolint in_container "$HADOLINT_IMAGE" "hadolint --config .hadolint.yaml Dockerfile" \
    Dockerfile .hadolint.yaml

# actionlint looks for the repository root (.git), which is not streamed in.
check actionlint in_container "$ACTIONLINT_IMAGE" "mkdir -p .git && actionlint -color" .github

check "javascript syntax" in_container "$NODE_IMAGE" "node --check web/static/app.js" web/static/app.js

compose_check() {
    local file
    for file in docker-compose.yml docker-compose.web.yml; do
        RDP_PASSWORD=lint WEB_PASSWORD=lint docker compose -f "$file" config --quiet || return 1
    done
}
if docker compose version >/dev/null 2>&1; then
    check "compose files" compose_check
else
    printf '==> compose files\n    skipped (docker compose is not installed)\n'
fi

if ((failures)); then
    printf '\n%d check(s) failed.\n' "$failures"
    exit 1
fi
printf '\nAll checks passed.\n'
