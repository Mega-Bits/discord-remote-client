#!/bin/bash
# Discord Remote Client - container entrypoint (PID 2, started by tini).
#
# Prepares the container and supervises the long-running services:
#   rdp variant: xrdp-sesman + xrdp
#   web variant: xrdp-sesman + xrdp + guacd + browser gateway
# The desktop session itself (PulseAudio, Openbox, Vesktop) is started by
# xrdp-sesman through /etc/xrdp/startwm.sh when a client logs in.
set -Eeuo pipefail

# shellcheck source=../lib/discord-remote-client/common.sh
. /usr/local/lib/discord-remote-client/common.sh

readonly VARIANT="${REMOTE_CLIENT_VARIANT:-rdp}"

log() { drc_log entrypoint "$@"; }
warn() { drc_log entrypoint "WARNING: $*" >&2; }
die() {
    drc_log entrypoint "ERROR: $*" >&2
    exit 1
}

# Secrets are kept in shell variables only. Unsetting the exported copies
# ensures no child process inherits them unless it is handed them explicitly.
rdp_password="${RDP_PASSWORD:-}"
web_password="${WEB_PASSWORD:-}"
unset RDP_PASSWORD WEB_PASSWORD

RDP_MAX_BPP="${RDP_MAX_BPP:-16}"
WEB_PORT="${WEB_PORT:-8080}"
XRDP_LOG_LEVEL="${XRDP_LOG_LEVEL:-INFO}"
XRDP_LOG_LEVEL="${XRDP_LOG_LEVEL^^}"

declare -A SERVICE_PIDS=()
readonly AS_GUACAMOLE=(setpriv --reuid=guacamole --regid=guacamole --init-groups --inh-caps=-all --no-new-privs)
readonly SERVICE_PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
TLS_CERT=""
TLS_KEY=""
CLEANED_UP=0
rdp_password_generated=0

generate_secret() {
    tr -dc 'A-Za-z0-9' </dev/urandom | head -c 24 || true
}

validate_settings() {
    case "$VARIANT" in
        rdp | web) ;;
        *) die "Unknown REMOTE_CLIENT_VARIANT=$VARIANT (expected rdp or web)." ;;
    esac

    case "$RDP_MAX_BPP" in
        8 | 15 | 16 | 24 | 32) ;;
        *) die "Invalid RDP_MAX_BPP=$RDP_MAX_BPP; expected 8, 15, 16, 24 or 32." ;;
    esac

    case "$XRDP_LOG_LEVEL" in
        ERROR | WARNING | INFO | DEBUG) ;;
        *) die "Invalid XRDP_LOG_LEVEL=$XRDP_LOG_LEVEL; expected ERROR, WARNING, INFO or DEBUG." ;;
    esac

    if [[ ! "$WEB_PORT" =~ ^[0-9]+$ ]] || ((WEB_PORT < 1 || WEB_PORT > 65535)) ||
        ((WEB_PORT == 3389 || WEB_PORT == 3350 || WEB_PORT == 4822)); then
        die "Invalid WEB_PORT=$WEB_PORT."
    fi
}

configure_passwords() {
    if [ -z "$rdp_password" ]; then
        rdp_password="$(generate_secret)"
        rdp_password_generated=1
        if [ "$VARIANT" = web ]; then
            log "RDP_PASSWORD is not set: using a random internal password (direct RDP logins are disabled)."
        else
            warn "RDP_PASSWORD is not set: generated a one-time password for this container start."
            log "RDP login: user 'discord', password '$rdp_password'"
        fi
    elif [ "$rdp_password" = changeme ]; then
        warn "RDP_PASSWORD is still the default 'changeme' - please set your own password."
    fi

    if [ "$VARIANT" = web ] && [ -z "$web_password" ]; then
        if [ "$rdp_password_generated" -eq 0 ]; then
            web_password="$rdp_password"
            log "WEB_PASSWORD is not set: the browser login uses RDP_PASSWORD."
        else
            web_password="$(generate_secret)"
            warn "WEB_PASSWORD is not set: generated a one-time password for this container start."
            log "Browser login password: '$web_password'"
        fi
    fi

    printf 'discord:%s\n' "$rdp_password" | chpasswd
}

configure_timezone() {
    local tz="${TZ:-Etc/UTC}"
    if [[ ! "$tz" =~ ^[A-Za-z0-9_+-]+(/[A-Za-z0-9_+-]+)*$ ]] || [ ! -f "/usr/share/zoneinfo/$tz" ]; then
        warn "Unknown timezone TZ=$tz - falling back to Etc/UTC."
        tz=Etc/UTC
    fi
    ln -snf "/usr/share/zoneinfo/$tz" /etc/localtime
    echo "$tz" >/etc/timezone
    export TZ="$tz"
}

# xrdp ships with a key pair generated at image build time, i.e. shared by
# every container of an image. Use a certificate that is unique per volume.
configure_tls() {
    if [ -n "${TLS_CERT_FILE:-}" ] || [ -n "${TLS_KEY_FILE:-}" ]; then
        [ -r "${TLS_CERT_FILE:-}" ] && [ -r "${TLS_KEY_FILE:-}" ] ||
            die "TLS_CERT_FILE and TLS_KEY_FILE must both point to readable files."
        TLS_CERT="$TLS_CERT_FILE"
        TLS_KEY="$TLS_KEY_FILE"
        log "Using the provided TLS certificate $TLS_CERT."
    else
        local dir="$DRC_STATE_DIR/tls" name="${TLS_COMMON_NAME:-discord-remote-client}"
        TLS_CERT="$dir/cert.pem"
        TLS_KEY="$dir/key.pem"
        if [ ! -s "$TLS_CERT" ] || [ ! -s "$TLS_KEY" ]; then
            log "Generating a self-signed TLS certificate for '$name'..."
            install -d -m 0755 "$DRC_STATE_DIR"
            install -d -m 0700 -o root -g root "$dir"
            openssl req -x509 -newkey rsa:3072 -sha256 -days 3650 -nodes \
                -subj "/CN=$name" \
                -addext "subjectAltName=DNS:$name,DNS:localhost,IP:127.0.0.1" \
                -keyout "$TLS_KEY" -out "$TLS_CERT" 2>/dev/null
            chmod 0600 "$TLS_KEY"
            chmod 0644 "$TLS_CERT"
        fi
    fi
    log "TLS certificate SHA-256 fingerprint: $(openssl x509 -noout -fingerprint -sha256 -in "$TLS_CERT" | cut -d= -f2)"
}

configure_xrdp() {
    sed -ri \
        -e "s|^max_bpp=.*|max_bpp=$RDP_MAX_BPP|" \
        -e "s|^certificate=.*|certificate=$TLS_CERT|" \
        -e "s|^key_file=.*|key_file=$TLS_KEY|" \
        -e "s|^ConsoleLevel=.*|ConsoleLevel=$XRDP_LOG_LEVEL|" \
        /etc/xrdp/xrdp.ini
    sed -ri -e "s|^ConsoleLevel=.*|ConsoleLevel=$XRDP_LOG_LEVEL|" /etc/xrdp/sesman.ini
}

prepare_home() {
    install -d -o discord -g discord -m 0755 "$DRC_HOME" "$DRC_HOME/.config"
    # Only touch files with wrong ownership: fast even with a large Discord
    # cache in the volume. Root-owned TLS material stays untouched.
    find "$DRC_HOME" -path "$DRC_STATE_DIR/tls" -prune -o \
        \( ! -user discord -o ! -group discord \) -exec chown -h discord:discord {} +
    # xrdp-sesman stores the X cookie with xauth, which warns about a missing file.
    [ -e "$DRC_HOME/.Xauthority" ] ||
        install -o discord -g discord -m 0600 /dev/null "$DRC_HOME/.Xauthority"
}

# Leftovers of a previous run of this container (docker restart) would make
# the X server pick another display or confuse the shutdown logic.
clean_runtime_leftovers() {
    rm -rf /tmp/runtime-discord-* "$DRC_RUNTIME_DIR"/web-tls
    rm -f /tmp/.X*-lock /tmp/.X11-unix/X* /run/xrdp/sockdir/* 2>/dev/null || true
}

# xrdp-sesman starts sessions with a clean environment. Hand non-secret
# settings to /etc/xrdp/startwm.sh through a file instead.
write_session_env() {
    local file="$DRC_RUNTIME_DIR/session.env" var
    install -d -m 0755 "$DRC_RUNTIME_DIR"
    {
        echo "# Generated by entrypoint.sh - settings for the desktop session (no secrets)."
        for var in TZ LANG LANGUAGE LC_ALL REMOTE_CLIENT_VARIANT VENCORD_USER_DATA_DIR \
            VESKTOP_RESTART_DELAY VESKTOP_EXTRA_FLAGS VESKTOP_MANAGE_SETTINGS; do
            if [[ -v $var ]]; then
                printf 'export %s=%q\n' "$var" "${!var}"
            fi
        done
    } >"$file.tmp"
    chmod 0644 "$file.tmp"
    mv -f "$file.tmp" "$file"
}

start_system_dbus() {
    install -d -m 0755 /run/dbus
    rm -f /run/dbus/pid /run/dbus/system_bus_socket
    dbus-daemon --system --fork
}

start_service() { # start_service <name> <command...>
    local name="$1"
    shift
    "$@" &
    SERVICE_PIDS[$name]=$!
}

start_xrdp() {
    install -d -m 0755 /run/xrdp
    install -d -m 1777 /run/xrdp/sockdir
    rm -f /run/xrdp/*.pid /var/run/xrdp*.pid

    # stdbuf: xrdp logs through stdio, which buffers whole blocks when stdout
    # is not a terminal - log lines would show up minutes late.
    log "Starting xrdp session manager..."
    start_service xrdp-sesman stdbuf -oL -eL /usr/sbin/xrdp-sesman --nodaemon
    wait_for_port 3350 "${SERVICE_PIDS[xrdp-sesman]}" xrdp-sesman || die "xrdp-sesman failed to start."

    log "Starting xrdp on port 3389 (max_bpp=$RDP_MAX_BPP)..."
    start_service xrdp stdbuf -oL -eL /usr/sbin/xrdp --nodaemon
    wait_for_port 3389 "${SERVICE_PIDS[xrdp]}" xrdp || die "xrdp failed to start."
}

start_guacd() {
    log "Starting guacd (Apache Guacamole proxy)..."
    start_service guacd "${AS_GUACAMOLE[@]}" env -i \
        PATH="$SERVICE_PATH" \
        HOME=/var/lib/guacamole \
        /usr/local/sbin/guacd -f -b 127.0.0.1 -l 4822 -L "${GUACD_LOG_LEVEL:-info}"
    wait_for_port 4822 "${SERVICE_PIDS[guacd]}" guacd || die "guacd failed to start."
}

start_gateway() {
    local tls_cert="" tls_key="" scheme=http

    if is_true "${WEB_TLS:-false}"; then
        local dir="$DRC_RUNTIME_DIR/web-tls"
        install -d -m 0700 -o guacamole -g guacamole "$dir"
        install -m 0644 -o guacamole -g guacamole "$TLS_CERT" "$dir/cert.pem"
        install -m 0600 -o guacamole -g guacamole "$TLS_KEY" "$dir/key.pem"
        tls_cert="$dir/cert.pem"
        tls_key="$dir/key.pem"
        scheme=https
    fi

    log "Starting browser gateway on $scheme://0.0.0.0:$WEB_PORT ..."
    start_service gateway "${AS_GUACAMOLE[@]}" env -i \
        PATH="$SERVICE_PATH" \
        HOME=/var/lib/guacamole \
        LANG=C.UTF-8 \
        TZ="$TZ" \
        PYTHONPATH=/opt/discord-remote-client/web \
        PYTHONDONTWRITEBYTECODE=1 \
        PYTHONUNBUFFERED=1 \
        WEB_PASSWORD="$web_password" \
        RDP_PASSWORD="$rdp_password" \
        RDP_MAX_BPP="$RDP_MAX_BPP" \
        WEB_PORT="$WEB_PORT" \
        WEB_TLS_CERT="$tls_cert" \
        WEB_TLS_KEY="$tls_key" \
        WEB_KEYBOARD_LAYOUT="${WEB_KEYBOARD_LAYOUT:-de-de-qwertz}" \
        WEB_AUDIO_INPUT="${WEB_AUDIO_INPUT:-true}" \
        WEB_SESSION_HOURS="${WEB_SESSION_HOURS:-24}" \
        WEB_ALLOWED_ORIGINS="${WEB_ALLOWED_ORIGINS:-}" \
        WEB_LOG_LEVEL="${WEB_LOG_LEVEL:-info}" \
        python3 -m gateway
    wait_for_port "$WEB_PORT" "${SERVICE_PIDS[gateway]}" gateway || die "The browser gateway failed to start."
}

# Ask running desktop sessions to shut down gracefully so Vesktop can flush
# its Discord session data before the X server goes away.
stop_desktop_sessions() {
    local pidfile pid pids=() i
    for pidfile in /tmp/runtime-discord-*/startwm.pid; do
        [ -r "$pidfile" ] || continue
        pid="$(cat "$pidfile" 2>/dev/null || true)"
        [[ "$pid" =~ ^[0-9]+$ ]] || continue
        if grep -qs startwm.sh "/proc/$pid/cmdline"; then
            kill -TERM "$pid" 2>/dev/null || true
            pids+=("$pid")
        fi
    done
    ((${#pids[@]})) || return 0

    log "Stopping desktop session..."
    for ((i = 0; i < 100; i++)); do
        local alive=0
        for pid in "${pids[@]}"; do
            if kill -0 "$pid" 2>/dev/null; then alive=1; fi
        done
        ((alive)) || return 0
        sleep 0.1
    done
    warn "Desktop session did not stop within 10s."
}

stop_services() {
    local name pid i alive
    for name in gateway guacd xrdp xrdp-sesman; do
        pid="${SERVICE_PIDS[$name]:-}"
        [ -n "$pid" ] && kill -TERM "$pid" 2>/dev/null || true
    done
    pkill -TERM -u discord 2>/dev/null || true

    for ((i = 0; i < 50; i++)); do
        alive=0
        for pid in "${SERVICE_PIDS[@]}"; do
            if kill -0 "$pid" 2>/dev/null; then alive=1; fi
        done
        ((alive)) || break
        sleep 0.1
    done
    for pid in "${SERVICE_PIDS[@]}"; do
        kill -KILL "$pid" 2>/dev/null || true
    done
    wait 2>/dev/null || true
}

cleanup() {
    ((CLEANED_UP)) && return 0
    CLEANED_UP=1
    trap - TERM INT

    stop_desktop_sessions
    log "Stopping services..."
    stop_services
    log "Stopped."
}

# Returns (with a failure status, which ends the container through errexit and
# the EXIT trap) as soon as one of the services exits.
supervise() {
    local pid name status=0
    set +e
    wait -n "${SERVICE_PIDS[@]}"
    status=$?
    set -e
    for name in "${!SERVICE_PIDS[@]}"; do
        pid="${SERVICE_PIDS[$name]}"
        if ! kill -0 "$pid" 2>/dev/null; then
            warn "$name exited unexpectedly (status $status) - stopping the container."
        fi
    done
    return 1
}

main() {
    trap cleanup EXIT
    trap 'log "Received stop signal."; exit 0' TERM INT

    log "Discord Remote Client ($VARIANT variant) starting..."
    validate_settings
    configure_timezone
    configure_passwords
    configure_tls
    configure_xrdp
    prepare_home
    clean_runtime_leftovers
    write_session_env
    start_system_dbus
    start_xrdp

    if [ "$VARIANT" = web ]; then
        start_guacd
        start_gateway
        if [ "$rdp_password_generated" -eq 1 ]; then
            log "Ready: open the browser gateway on port $WEB_PORT."
        else
            log "Ready: open the browser gateway on port $WEB_PORT (RDP clients can still use port 3389)."
        fi
    else
        log "Ready: connect with an RDP client to port 3389 as user 'discord'."
    fi

    supervise
}

main "$@"
