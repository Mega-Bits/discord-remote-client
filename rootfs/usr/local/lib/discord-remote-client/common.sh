# shellcheck shell=bash
# Shared helpers for the Discord Remote Client container scripts.

# Used by the scripts that source this file.
# shellcheck disable=SC2034
DRC_RUNTIME_DIR=/run/discord-remote-client
DRC_HOME=/home/discord
DRC_STATE_DIR="$DRC_HOME/.config/discord-remote-client"

# log <component> <message...>
drc_log() {
    local component="$1"
    shift
    printf '%s [%s] %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$component" "$*"
}

# is_true <value> - accepts 1/true/yes/on (case-insensitive)
is_true() {
    case "${1,,}" in
        1 | true | yes | on) return 0 ;;
        *) return 1 ;;
    esac
}

# port_listening <port> - true if a TCP socket is listening on <port>.
# Reads /proc instead of connecting, so health checks leave no log noise.
# /proc/net/tcp6 is missing when the kernel has IPv6 disabled, and mawk aborts
# on unreadable input files, so only existing tables are passed.
port_listening() {
    local hex table tables=()
    printf -v hex '%04X' "$1"
    for table in /proc/net/tcp /proc/net/tcp6; do
        [[ -r $table ]] && tables+=("$table")
    done
    ((${#tables[@]})) || return 1
    awk -v suffix=":$hex" '
        $4 == "0A" && substr($2, length($2) - 4) == suffix { found = 1; exit }
        END { exit !found }
    ' "${tables[@]}"
}

# wait_for_port <port> <pid> <name> [timeout-seconds]
wait_for_port() {
    local port="$1" pid="$2" name="$3" timeout="${4:-20}" i
    for ((i = 0; i < timeout * 5; i++)); do
        port_listening "$port" && return 0
        if ! kill -0 "$pid" 2>/dev/null; then
            echo "$name exited during startup." >&2
            return 1
        fi
        sleep 0.2
    done
    echo "$name did not start listening on port $port within ${timeout}s." >&2
    return 1
}
