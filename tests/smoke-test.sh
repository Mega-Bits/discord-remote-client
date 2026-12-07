#!/usr/bin/env bash
# Container smoke test.
#
# Starts an image, opens a real desktop session through Apache Guacamole and
# checks Vesktop, the audio devices, the window manager, session reuse, a
# restart and a clean shutdown.
#
#   tests/smoke-test.sh web IMAGE
#   tests/smoke-test.sh rdp IMAGE CLIENT_IMAGE
#
# For the rdp variant, CLIENT_IMAGE must be a web image: its guacd acts as the
# RDP client. Only Docker is needed on the host.
set -Eeuo pipefail

variant="${1:-}"
image="${2:-}"
client_image="${3:-}"

usage() {
    echo "usage: $0 web IMAGE | $0 rdp IMAGE CLIENT_IMAGE" >&2
    exit 2
}
case "$variant" in
    web) [ -n "$image" ] || usage ;;
    rdp) [ -n "$image" ] && [ -n "$client_image" ] || usage ;;
    *) usage ;;
esac

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
client_script="$here/smoke_client.py"
# Containers and networks carry this label, so CI can remove leftovers of a
# cancelled run without touching anything else on a shared Docker host.
smoke_label="discord-remote-client.smoke-test=${SMOKE_RUN_ID:-local}"
run_id="drc-smoke-$$-$RANDOM"
network="$run_id"
target="$run_id-target"
rdp_password="Smoke-$RANDOM-$RANDOM-$RANDOM"
web_password="Web-$RANDOM-$RANDOM-$RANDOM"
startup_timeout="${SMOKE_STARTUP_TIMEOUT:-120}"
failed_step=""

if [ -t 1 ]; then
    bold=$'\033[1m' green=$'\033[32m' red=$'\033[31m' reset=$'\033[0m'
else
    bold="" green="" red="" reset=""
fi

step() {
    failed_step="$*"
    printf '\n%s==> %s%s\n' "$bold" "$*" "$reset"
}
pass() { printf '  %s✔%s %s\n' "$green" "$reset" "$*"; }

dump_state() {
    {
        echo "----- container log (last 200 lines) -----"
        docker logs --tail 200 "$target" 2>&1 || true
        echo "----- processes -----"
        docker exec "$target" ps -eo pid,user,args 2>/dev/null | cut -c1-200 || true
    } >&2
}

fail() {
    printf '  %s✘ %s%s\n' "$red" "$*" "$reset" >&2
    dump_state
    exit 1
}

cleanup() {
    local status=$?
    docker rm -f "$target" >/dev/null 2>&1 || true
    docker network rm "$network" >/dev/null 2>&1 || true
    if [ "$status" -ne 0 ] && [ -n "$failed_step" ]; then
        printf '\n%sSmoke test failed: %s%s\n' "$red" "$failed_step" "$reset" >&2
    fi
}
trap cleanup EXIT
# Stop at the next command on Ctrl+C or a cancelled CI job (SIGTERM already
# runs the EXIT trap).
trap 'exit 130' INT

# wait_for <description> <timeout-seconds> <command...>
wait_for() {
    local what="$1" timeout="$2" deadline
    shift 2
    deadline=$((SECONDS + timeout))
    until "$@" >/dev/null 2>&1; do
        if [ "$(docker inspect -f '{{.State.Running}}' "$target" 2>/dev/null)" != true ]; then
            fail "$what: the container stopped"
        fi
        ((SECONDS < deadline)) || fail "$what: not ready after ${timeout}s"
        sleep 1
    done
    pass "$what"
}

in_target() { docker exec "$target" "$@"; }
as_discord() { docker exec -u discord "$target" "$@"; }

run_client() {
    if [ "$variant" = web ]; then
        docker exec -i "$target" python3 - "$@" \
            web --url http://127.0.0.1:8080 --password "$web_password" <"$client_script"
    else
        # shellcheck disable=SC2016 # expanded by the client container's shell
        docker run --rm -i --label "$smoke_label" --network "$network" --entrypoint /bin/bash "$client_image" -c '
            guacd -f -b 127.0.0.1 -l 4822 -L warning </dev/null &
            for _ in $(seq 100); do
                (exec 3<>/dev/tcp/127.0.0.1/4822) 2>/dev/null && break
                sleep 0.1
            done
            exec python3 - "$@"' smoke-client \
            "$@" guacd --guacd 127.0.0.1:4822 --rdp-host "$target" --rdp-password "$rdp_password" <"$client_script"
    fi
}

open_session() {
    local output
    if ! output="$(run_client --frames 5 --timeout 90 2>&1)"; then
        printf '%s\n' "$output" >&2
        fail "$1"
    fi
    pass "$1: $output"
}

vesktop_main_processes() {
    # Electron's helper processes have a --type= switch. An exited helper that
    # is not reaped yet (a zombie, state Z) has no arguments left, so it would
    # look like a main process.
    in_target ps -e -o user=,stat=,comm=,args= |
        awk '$1 == "discord" && $2 !~ /^Z/ && $3 == "vesktop" && !/--type=/ { n++ } END { print n + 0 }'
}

session_checks() {
    wait_for "Vesktop is running" 60 in_target pgrep -u discord -x vesktop

    local runtime display
    runtime="$(in_target sh -c 'ls -d /tmp/runtime-discord-* 2>/dev/null | head -n 1')"
    [ -n "$runtime" ] || fail "no session runtime directory in /tmp"
    display=":${runtime##*-}"
    pass "desktop session on display $display"

    wait_for "PulseAudio has the xrdp sink and source" 30 \
        as_discord sh -c "pactl -s 'unix:$runtime/pulse/native' list short sinks | grep -q xrdp-sink &&
            pactl -s 'unix:$runtime/pulse/native' list short sources | grep -q xrdp-source"
    grep -q '^Default Sink: xrdp-sink$' <<<"$(as_discord pactl -s "unix:$runtime/pulse/native" info)" ||
        fail "xrdp-sink is not the default sink"
    pass "xrdp-sink is the default sink"

    wait_for "a Vesktop window is mapped" 60 \
        as_discord env DISPLAY="$display" XAUTHORITY=/home/discord/.Xauthority sh -c 'wmctrl -lx | grep -qi vesktop'

    wait_for "Vesktop settings are managed (no tray)" 30 \
        in_target jq -e '.tray == false and .minimizeToTray == false' /home/discord/.config/vesktop/settings.json
    in_target test ! -e /opt/Vesktop/resources/package-type || fail "the Vesktop updater marker exists"
    pass "the in-app updater is disabled"
}

web_checks() {
    local output
    # -i: python3 reads the checks from stdin. The last line proves that they ran.
    output="$(docker exec -i "$target" python3 - <<'EOF'
import json
import urllib.error
import urllib.request

base = "http://127.0.0.1:8080"

def get(path, method="GET", body=None, headers=None):
    request = urllib.request.Request(base + path, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=10) as response:
            return response.status, dict(response.headers), response.read()
    except urllib.error.HTTPError as error:
        return error.code, dict(error.headers), error.read()

status, headers, body = get("/")
assert status == 200 and b"guacamole-common-js" in body, status
assert "frame-ancestors 'none'" in headers.get("Content-Security-Policy", ""), headers
status, _, body = get("/vendor/guacamole-common-js/all.min.js")
assert status == 200 and len(body) > 10000, status
status, _, body = get("/api/session")
assert status == 200 and json.loads(body)["authenticated"] is False, body
status, _, _ = get("/tunnel")
assert status == 401, status
status, _, _ = get("/api/login", "POST", b'{"password": "wrong"}', {"Content-Type": "application/json"})
assert status == 401, status
status, _, _ = get("/../../etc/passwd")
assert status == 404, status
print("gateway HTTP checks passed")
EOF
)" || fail "HTTP checks of the gateway failed"
    [ "$output" = "gateway HTTP checks passed" ] || fail "the HTTP checks of the gateway did not run"
    pass "gateway serves the client, rejects bad logins and unauthenticated tunnels"
}

stop_container() {
    local started since status
    started=$SECONDS
    since="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    docker stop -t 30 "$target" >/dev/null
    status="$(docker inspect -f '{{.State.ExitCode}}' "$target")"
    [ "$status" -eq 0 ] || fail "exit code $status after docker stop"
    grep -q '\[entrypoint\] Stopped\.' <<<"$(docker logs --since "$since" "$target" 2>&1)" ||
        fail "no clean shutdown in the log"
    pass "stopped cleanly in $((SECONDS - started))s (exit code 0)"
}

# ---------------------------------------------------------------------------

printf '%sSmoke test: %s variant, image %s%s\n' "$bold" "$variant" "$image" "$reset"

step "Starting the container"
docker network create --label "$smoke_label" "$network" >/dev/null
env_args=(-e "RDP_PASSWORD=$rdp_password" -e TZ=Europe/Berlin)
[ "$variant" = web ] && env_args+=(-e "WEB_PASSWORD=$web_password")
docker run -d --name "$target" --label "$smoke_label" --network "$network" --shm-size 512m \
    "${env_args[@]}" "$image" >/dev/null
pass "started $target"
wait_for "services are listening" "$startup_timeout" in_target /usr/local/bin/healthcheck
[ "$(in_target printenv REMOTE_CLIENT_VARIANT)" = "$variant" ] || fail "the image is not the $variant variant"
pass "image variant is $variant"

if [ "$variant" = web ]; then
    step "Checking the browser gateway"
    web_checks
fi

step "Opening a desktop session"
open_session "first frames received"

step "Checking the desktop session"
session_checks

step "Reconnecting"
open_session "reconnected to the running session"
count="$(vesktop_main_processes)"
[ "$count" = 1 ] || fail "expected one Vesktop main process, found $count"
pass "still exactly one Vesktop instance"

step "Restarting the container"
stop_container
docker start "$target" >/dev/null
wait_for "services are listening again" "$startup_timeout" in_target /usr/local/bin/healthcheck
open_session "session works after the restart"
wait_for "Vesktop is running again" 60 in_target pgrep -u discord -x vesktop

step "Stopping the container"
stop_container

failed_step=""
printf '\n%s%sSmoke test passed (%s variant).%s\n' "$bold" "$green" "$variant" "$reset"
