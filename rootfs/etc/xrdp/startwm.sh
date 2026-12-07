#!/bin/bash
# Desktop session for the xrdp user "discord", started by xrdp-sesman.
#
#   PulseAudio  native daemon with the xrdp sink/source (speaker + microphone)
#   Openbox     window manager; Vesktop windows open maximized and undecorated
#   Vesktop     supervised and restarted automatically when it exits
set -Euo pipefail

# Non-secret settings from the container environment (see entrypoint.sh).
if [ -r /run/discord-remote-client/session.env ]; then
    # shellcheck source=/dev/null
    . /run/discord-remote-client/session.env
fi

export HOME=/home/discord
export USER=discord
export LOGNAME=discord
export SHELL=/bin/bash
export XDG_SESSION_TYPE=x11
export XDG_CONFIG_HOME="$HOME/.config"
export VENCORD_USER_DATA_DIR="${VENCORD_USER_DATA_DIR:-$HOME/.config/vesktop}"
unset WAYLAND_DISPLAY

if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ]; then
    exec dbus-run-session -- "$0" "$@"
fi

log() { printf '%s [session] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$*"; }

is_true() {
    case "${1,,}" in
        1 | true | yes | on) return 0 ;;
        *) return 1 ;;
    esac
}

# ":10.0" -> "10"
display_id="${DISPLAY:-}"
display_id="${display_id##*:}"
display_id="${display_id%%.*}"
display_id="$(printf '%s' "$display_id" | tr -cd '0-9' | head -c 8)"
[ -n "$display_id" ] || display_id=rdp

export XDG_RUNTIME_DIR="/tmp/runtime-discord-$display_id"
mkdir -p "$XDG_RUNTIME_DIR"
chmod 700 "$XDG_RUNTIME_DIR"
echo "$$" >"$XDG_RUNTIME_DIR/startwm.pid"

export PULSE_RUNTIME_PATH="$XDG_RUNTIME_DIR/pulse"
export PULSE_SERVER="unix:$PULSE_RUNTIME_PATH/native"

RESTART_DELAY="${VESKTOP_RESTART_DELAY:-2}"
[[ "$RESTART_DELAY" =~ ^[0-9]+$ ]] || RESTART_DELAY=2
readonly RESTART_DELAY
readonly PULSE_LOG="$XDG_RUNTIME_DIR/pulseaudio.log"

VESKTOP_FLAGS=(
    --no-sandbox
    --ozone-platform=x11
    --disable-gpu
    --disable-gpu-compositing
    --disable-software-rasterizer
)
if [ -n "${VESKTOP_EXTRA_FLAGS:-}" ]; then
    read -r -a extra_flags <<<"$VESKTOP_EXTRA_FLAGS"
    VESKTOP_FLAGS+=("${extra_flags[@]}")
fi

PULSE_PID=""
OPENBOX_PID=""
VESKTOP_PID=""

stop_pid() { # stop_pid <pid> <timeout-seconds>
    local pid="$1" timeout="$2" i
    [ -n "$pid" ] || return 0
    kill -TERM "$pid" 2>/dev/null || return 0
    for ((i = 0; i < timeout * 10; i++)); do
        kill -0 "$pid" 2>/dev/null || return 0
        sleep 0.1
    done
    kill -KILL "$pid" 2>/dev/null || true
}

cleanup_session() {
    trap - TERM INT HUP EXIT
    log "Ending desktop session..."
    # Vesktop gets time to shut down cleanly and flush the Discord session.
    stop_pid "$VESKTOP_PID" 8
    pkill -TERM -u "$(id -u)" -x vesktop 2>/dev/null || true
    stop_pid "$OPENBOX_PID" 2
    stop_pid "$PULSE_PID" 2
    rm -f "$XDG_RUNTIME_DIR/startwm.pid"
    exit 0
}
trap cleanup_session TERM INT HUP EXIT

# Audio problems are logged loudly but do not end the session: text chat and
# the rest of Discord keep working, and the next login retries.
audio_error() {
    log "ERROR: $* - continuing without RDP audio."
    sed 's/^/    pulseaudio: /' "$PULSE_LOG" 2>/dev/null || true
    return 1
}

# pulse_has <sinks|sources> <name>
# awk reads the whole list: an early exit (grep -q) could hit pactl with
# SIGPIPE, which pipefail would report as a failure.
pulse_has() {
    pactl list short "$1" | awk -v name="$2" '$2 == name { found = 1 } END { exit !found }'
}

start_pulseaudio() {
    log "Starting PulseAudio with the xrdp sink/source..."
    mkdir -p "$PULSE_RUNTIME_PATH"
    pulseaudio \
        --daemonize=no \
        --exit-idle-time=-1 \
        --log-target=stderr \
        --log-level=notice \
        -n -F /etc/discord-remote-client/pulse/session.pa \
        >"$PULSE_LOG" 2>&1 &
    PULSE_PID=$!

    local i
    for ((i = 0; i < 60; i++)); do
        pactl info >/dev/null 2>&1 && break
        kill -0 "$PULSE_PID" 2>/dev/null || {
            audio_error "PulseAudio exited during startup"
            return
        }
        sleep 0.5
    done
    pactl info >/dev/null 2>&1 || {
        audio_error "PulseAudio did not become ready"
        return
    }

    if ! /usr/libexec/pulseaudio-module-xrdp/load_pa_modules.sh >/dev/null; then
        audio_error "The xrdp PulseAudio modules failed to load"
        return
    fi

    pulse_has sinks xrdp-sink || {
        audio_error "xrdp-sink is missing"
        return
    }
    pulse_has sources xrdp-source || {
        audio_error "xrdp-source is missing"
        return
    }

    pactl set-default-sink xrdp-sink
    pactl set-default-source xrdp-source
    pactl set-sink-mute xrdp-sink 0 || true
    pactl set-source-mute xrdp-source 0 || true
    pactl set-sink-volume xrdp-sink 100% || true
    pactl set-source-volume xrdp-source 100% || true
    log "Audio ready: xrdp-sink (speaker) and xrdp-source (microphone) are the defaults."
}

# json_update <file> <jq-filter> - edit a JSON object file in place.
json_update() {
    local file="$1" filter="$2" tmp
    if [ -s "$file" ] && ! jq -e 'type == "object"' "$file" >/dev/null 2>&1; then
        log "WARNING: $file is not a valid JSON object - leaving it untouched."
        return 0
    fi
    [ -s "$file" ] || echo '{}' >"$file"
    tmp="$(mktemp "$file.XXXXXX")"
    if jq --indent 4 "$filter" "$file" >"$tmp" && ! cmp -s "$tmp" "$file"; then
        mv -f "$tmp" "$file"
    else
        rm -f "$tmp"
    fi
}

# A remote session has no system tray: closing or minimizing Vesktop to the
# tray would leave an empty desktop. The first-launch wizard asks questions
# that do not apply in a container, so it is skipped for new profiles.
manage_vesktop_settings() {
    is_true "${VESKTOP_MANAGE_SETTINGS:-true}" || return 0
    mkdir -p "$VENCORD_USER_DATA_DIR"
    json_update "$VENCORD_USER_DATA_DIR/settings.json" \
        '.tray = false | .minimizeToTray = false | .hardwareAcceleration = false | .discordBranch //= "stable"'
    json_update "$VENCORD_USER_DATA_DIR/state.json" \
        'if has("firstLaunch") then . else .firstLaunch = false end'
}

start_openbox() {
    log "Starting Openbox..."
    openbox --config-file /etc/discord-remote-client/openbox/rc.xml --sm-disable &
    OPENBOX_PID=$!
}

run_vesktop() {
    local delay="$RESTART_DELAY" started runtime status
    log "Starting Vesktop (data: $VENCORD_USER_DATA_DIR)..."
    while true; do
        started=$SECONDS
        /usr/bin/vesktop "${VESKTOP_FLAGS[@]}" &
        VESKTOP_PID=$!
        status=0
        wait "$VESKTOP_PID" || status=$?
        VESKTOP_PID=""
        runtime=$((SECONDS - started))

        ((runtime >= 30)) && delay="$RESTART_DELAY"
        log "Vesktop exited with status $status after ${runtime}s - restarting in ${delay}s."
        sleep "$delay" &
        wait $! || true

        # Back off exponentially (max. 60s) while Vesktop keeps crashing on start.
        if ((runtime < 30)); then
            delay=$((delay < 1 ? 1 : delay * 2))
            ((delay > 60)) && delay=60
        fi
    done
}

start_pulseaudio
manage_vesktop_settings
start_openbox
run_vesktop
