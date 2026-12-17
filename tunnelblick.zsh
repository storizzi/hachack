#!/usr/bin/env zsh

# tunnelblick.zsh - Advanced Tunnelblick VPN control script
# Author: Simon Huggins
# Usage: ./tunnelblick.zsh [options] command [connection_name]
#
# Tunnelblick reports a connection that is not connected as EXITING (its idle state, not a
# transition), CONNECTED once it is up, and OpenVPN's own states (CONNECTING, WAIT, AUTH, GET_CONFIG,
# ASSIGN_IP, ADD_ROUTES, RECONNECTING, SLEEP, ...) in between. Every AppleScript call has a hard
# time limit and every wait is measured on the wall clock, so no command can hang past its timeout.

# Default configuration
typeset -A CONFIG
CONFIG[timeout]=30            # Timeout in seconds for operations
CONFIG[poll_interval]=1       # Status polling interval in seconds
CONFIG[verbose]=0             # Verbose output (0=off, 1=on)
CONFIG[quiet]=0               # Quiet mode (0=off, 1=on)
CONFIG[health_host]=${TUNNELBLICK_HEALTH_HOST:-www.apple.com}  # Name that must resolve while connected
CONFIG[osa_timeout]=${TUNNELBLICK_OSA_TIMEOUT:-15}             # Most seconds one AppleScript call may take
CONFIG[start_grace]=${TUNNELBLICK_START_GRACE:-10}             # Seconds a connect may stay idle before it counts as not started

# Exit codes
SUCCESS=0
ERR_INVALID_ARGS=1
ERR_CONNECTION_NOT_FOUND=2
ERR_TUNNELBLICK_NOT_RUNNING=3
ERR_OPERATION_TIMEOUT=4
ERR_OPERATION_FAILED=5
ERR_UNHEALTHY=6               # Connected, but DNS lookups fail through the tunnel
ERR_NOT_CONNECTED=7

# Function to print help message
function show_help() {
    cat << EOF
Usage: $0 [options] command [connection_name]

Commands:
  list                    List all available Tunnelblick connections
  status [connection]     Show status of all connections or a specific connection
  connect <connection>    Connect to the specified VPN
  disconnect [connection] Disconnect from the specified VPN or all active VPNs if none specified
  toggle <connection>     Toggle connection state
  check <connection>      Exit 0 if connected and DNS works, 6 if connected but DNS fails, 7 if not connected
  reconnect <connection>  Disconnect and connect again
  monitor <connection>    Monitor connection status continuously

A connection that reports CONNECTED but cannot resolve names (the tunnel died while
Tunnelblick still shows it up, e.g. after the Mac wakes) is unhealthy: 'connect'
reconnects it. The name checked is \$TUNNELBLICK_HEALTH_HOST (default www.apple.com).

Options:
  -t, --timeout SEC       Set timeout for operations (default: ${CONFIG[timeout]}s)
  -p, --poll SEC          Set polling interval (default: ${CONFIG[poll_interval]}s)
  -v, --verbose           Enable verbose output
  -q, --quiet             Enable quiet mode (minimal output)
  -h, --help              Show this help message

Environment:
  TUNNELBLICK_HEALTH_HOST   Name that must resolve while connected (default www.apple.com)
  TUNNELBLICK_OSA_TIMEOUT   Most seconds one Tunnelblick AppleScript call may take (default 15)
  TUNNELBLICK_START_GRACE   Seconds a connect may stay idle before it counts as not started (default 10)

Examples:
  $0 list
  $0 status "Work VPN"
  $0 -t 60 connect "Work VPN"
  $0 --verbose disconnect "Work VPN"
  $0 disconnect             # Disconnect all active VPNs
  $0 -q toggle "Personal VPN"
  $0 monitor "Work VPN"
EOF
}

# Function to log messages
function log() {
    local level=$1
    shift
    local message="$@"

    if [[ $level == "error" ]]; then
        echo "ERROR: $message" >&2
    elif [[ $level == "warning" ]]; then
        [[ ${CONFIG[quiet]} -eq 0 ]] && echo "WARNING: $message" >&2
    elif [[ $level == "info" ]]; then
        [[ ${CONFIG[quiet]} -eq 0 ]] && echo "$message"
    elif [[ $level == "debug" ]]; then
        [[ ${CONFIG[verbose]} -eq 1 && ${CONFIG[quiet]} -eq 0 ]] && echo "DEBUG: $message"
    fi
    return 0
}

# Run a command with a hard time limit (perl's alarm survives exec; macOS has no timeout(1))
function with_time_limit() {
    local secs=$1
    shift
    if [[ -x /usr/bin/perl ]]; then
        /usr/bin/perl -e 'alarm shift @ARGV; exec @ARGV or exit 127' "$secs" "$@"
    else
        "$@"
    fi
}

# Run an AppleScript with a time limit: its lines, then '--', then its arguments.
# Arguments reach the script as argv, so a name with quotes in it cannot break the script.
function osa() {
    local -a lines
    while [[ $# -gt 0 && "$1" != "--" ]]; do
        lines+=(-e "$1")
        shift
    done
    [[ "$1" == "--" ]] && shift
    with_time_limit ${CONFIG[osa_timeout]} osascript "${lines[@]}" "$@" 2>/dev/null
}

# Not connected and not trying to be
function is_idle_state() { [[ "$1" == "EXITING" || "$1" == "DISCONNECTED" ]]; }

# Function to check if Tunnelblick is running
function ensure_tunnelblick_running() {
    log "debug" "Checking if Tunnelblick is running..."

    if ! pgrep -qx Tunnelblick; then
        log "info" "Starting Tunnelblick..."
        open -a Tunnelblick

        # Wait for Tunnelblick to start
        local counter=0
        while ! pgrep -qx Tunnelblick; do
            sleep 0.5
            counter=$((counter + 1))
            if [[ $counter -gt 10 ]]; then
                log "error" "Failed to start Tunnelblick"
                return $ERR_TUNNELBLICK_NOT_RUNNING
            fi
        done

        # Give it a moment to initialize
        sleep 2
        log "debug" "Tunnelblick is now running"
    else
        log "debug" "Tunnelblick is already running"
    fi

    return $SUCCESS
}

# Function to check if a connection exists (exact name)
function connection_exists() {
    local connection_name="$1"
    log "debug" "Checking if connection '$connection_name' exists..."
    [[ -n "$connection_name" ]] || return $ERR_CONNECTION_NOT_FOUND
    local found=$(osa 'on run argv' \
        "with timeout of ${CONFIG[osa_timeout]} seconds" \
        'tell application "Tunnelblick" to set nms to name of configurations' \
        'end timeout' \
        'return nms contains {item 1 of argv}' \
        'end run' -- "$connection_name")
    if [[ "$found" == "true" ]]; then
        log "debug" "Connection '$connection_name' exists"
        return $SUCCESS
    fi
    log "debug" "Connection '$connection_name' does not exist"
    return $ERR_CONNECTION_NOT_FOUND
}

# Function to get connection status (empty when Tunnelblick does not answer in time)
function get_connection_state() {
    local connection_name="$1"
    osa 'on run argv' \
        "with timeout of ${CONFIG[osa_timeout]} seconds" \
        'tell application "Tunnelblick" to get state of first configuration where name is (item 1 of argv)' \
        'end timeout' \
        'end run' -- "$connection_name"
}

# Every connection as "name<TAB>state" lines
function all_connection_states() {
    osa 'on run argv' \
        "with timeout of ${CONFIG[osa_timeout]} seconds" \
        'tell application "Tunnelblick" to set {nms, sts} to {name of configurations, state of configurations}' \
        'end timeout' \
        'set out to ""' \
        'repeat with i from 1 to count of nms' \
        'set out to out & (item i of nms) & tab & (item i of sts) & linefeed' \
        'end repeat' \
        'return out' \
        'end run' -- | sed '/^$/d'
}

# Function to check that names resolve (two tries, 5s each)
function dns_works() {
    local i
    for i in 1 2; do
        host -W 5 "${CONFIG[health_host]}" >/dev/null 2>&1 && return $SUCCESS
        sleep 1
    done
    return $ERR_UNHEALTHY
}

# Function to check a connection is connected and usable
function check_connection() {
    local connection_name="$1"

    ensure_tunnelblick_running || return $?
    connection_exists "$connection_name" || {
        log "error" "Connection '$connection_name' not found"
        return $ERR_CONNECTION_NOT_FOUND
    }

    local conn_state=$(get_connection_state "$connection_name")
    if [[ "$conn_state" != "CONNECTED" ]]; then
        log "info" "'$connection_name' is not connected (state: ${conn_state:-unknown})"
        return $ERR_NOT_CONNECTED
    fi
    if dns_works; then
        log "info" "'$connection_name' is connected and healthy"
        return $SUCCESS
    fi
    log "warning" "'$connection_name' is CONNECTED but '${CONFIG[health_host]}' does not resolve"
    return $ERR_UNHEALTHY
}

# Function to disconnect and connect again
function reconnect_vpn() {
    local connection_name="$1"
    disconnect_vpn "$connection_name" || return $?
    connect_vpn "$connection_name"
}

# Function to list all available connections
function list_connections() {
    log "debug" "Listing all available connections..."

    ensure_tunnelblick_running || return $?

    log "info" "Available Tunnelblick connections:"
    local lines=$(all_connection_states)

    if [[ -z "$lines" ]]; then
        log "info" "No connections found"
        return $SUCCESS
    fi

    local name state
    while IFS=$'\t' read -r name state; do
        [[ -n "$name" ]] && log "info" "- $name: $state"
    done <<< "$lines"

    return $SUCCESS
}

# Function to show connection status
function show_status() {
    local connection_name="$1"

    ensure_tunnelblick_running || return $?

    if [[ -z "$connection_name" ]]; then
        # Show status of all connections
        log "info" "Status of all Tunnelblick connections:"
        list_connections
    else
        # Check if connection exists
        connection_exists "$connection_name" || {
            log "error" "Connection '$connection_name' not found"
            return $ERR_CONNECTION_NOT_FOUND
        }

        # Show status of specific connection
        local conn_state=$(get_connection_state "$connection_name")
        log "info" "Status of '$connection_name': ${conn_state:-UNKNOWN}"
    fi

    return $SUCCESS
}

# Function to monitor a connection continuously
function monitor_connection() {
    local connection_name="$1"

    ensure_tunnelblick_running || return $?

    # Check if connection exists
    connection_exists "$connection_name" || {
        log "error" "Connection '$connection_name' not found"
        return $ERR_CONNECTION_NOT_FOUND
    }

    log "info" "Monitoring '$connection_name'. Press Ctrl+C to stop..."
    local last_state=""

    while true; do
        local current_state=$(get_connection_state "$connection_name")

        if [[ "$current_state" != "$last_state" ]]; then
            log "info" "$(date '+%Y-%m-%d %H:%M:%S') - '$connection_name': ${current_state:-UNKNOWN}"
            last_state="$current_state"
        fi

        sleep ${CONFIG[poll_interval]}
    done
}

# Function to connect to a VPN with timeout
function connect_vpn() {
    local connection_name="$1"

    ensure_tunnelblick_running || return $?

    # Check if connection exists
    connection_exists "$connection_name" || {
        log "error" "Connection '$connection_name' not found"
        return $ERR_CONNECTION_NOT_FOUND
    }

    # Check current status
    local conn_state=$(get_connection_state "$connection_name")
    if [[ "$conn_state" == "CONNECTED" ]]; then
        if dns_works; then
            log "info" "Connection '$connection_name' is already connected"
            return $SUCCESS
        fi
        log "warning" "Connection '$connection_name' is CONNECTED but '${CONFIG[health_host]}' does not resolve; reconnecting"
        disconnect_vpn "$connection_name" || return $?
    elif [[ -n "$conn_state" ]] && ! is_idle_state "$conn_state"; then
        log "info" "Connection '$connection_name' is already starting (state: $conn_state); waiting for it"
    fi

    local deadline=$((SECONDS + ${CONFIG[timeout]}))
    local started=$SECONDS
    log "info" "Connecting to '$connection_name'..."
    osa 'on run argv' \
        "with timeout of ${CONFIG[osa_timeout]} seconds" \
        'tell application "Tunnelblick" to connect (item 1 of argv)' \
        'end timeout' \
        'end run' -- "$connection_name" >/dev/null

    # Wait for the connection, on the wall clock. Right after the connect command the state can
    # still read EXITING (idle); that only counts as a failure once the connection has started and
    # fallen back to idle, or has not started at all within the start grace.
    local left_idle=0
    while (( SECONDS < deadline )); do
        conn_state=$(get_connection_state "$connection_name")
        log "debug" "State: ${conn_state:-no answer} (waited $((SECONDS - started))s)"

        if [[ "$conn_state" == "CONNECTED" ]]; then
            log "info" "Successfully connected to '$connection_name'"
            return $SUCCESS
        elif [[ -z "$conn_state" ]]; then
            log "debug" "Tunnelblick did not answer, asking again..."
        elif is_idle_state "$conn_state"; then
            if (( left_idle )); then
                log "error" "Connection failed: '$connection_name' went back to $conn_state"
                return $ERR_OPERATION_FAILED
            elif (( SECONDS - started >= ${CONFIG[start_grace]} )); then
                log "error" "Connection did not start: '$connection_name' is still $conn_state after ${CONFIG[start_grace]}s"
                return $ERR_OPERATION_FAILED
            fi
        else
            left_idle=1
            log "debug" "Intermediate state '$conn_state', continuing to wait..."
        fi

        sleep ${CONFIG[poll_interval]}
    done

    log "error" "Connection timed out after ${CONFIG[timeout]} seconds (last state: ${conn_state:-no answer})"
    return $ERR_OPERATION_TIMEOUT
}

# Disconnect every connection that is not idle
function disconnect_all() {
    ensure_tunnelblick_running || return $?
    local lines=$(all_connection_states)
    local -a active
    local name state
    while IFS=$'\t' read -r name state; do
        [[ -n "$name" ]] && ! is_idle_state "$state" && active+=("$name")
    done <<< "$lines"
    if (( ${#active} == 0 )); then
        log "info" "No active connections"
        return $SUCCESS
    fi
    local rc=$SUCCESS c
    for c in "${active[@]}"; do
        disconnect_vpn "$c" || rc=$?
    done
    return $rc
}

# Function to disconnect from a VPN with timeout
function disconnect_vpn() {
    local connection_name="$1"

    if [[ -z "$connection_name" ]]; then
        disconnect_all
        return $?
    fi

    ensure_tunnelblick_running || return $?

    # Check if connection exists
    connection_exists "$connection_name" || {
        log "error" "Connection '$connection_name' not found"
        return $ERR_CONNECTION_NOT_FOUND
    }

    # Check current status: idle (EXITING) means there is nothing to disconnect
    local conn_status=$(get_connection_state "$connection_name")
    if is_idle_state "$conn_status"; then
        log "info" "Connection '$connection_name' is already disconnected"
        return $SUCCESS
    fi

    local deadline=$((SECONDS + ${CONFIG[timeout]}))
    local started=$SECONDS
    log "info" "Disconnecting from '$connection_name' (state: ${conn_status:-no answer})..."
    osa 'on run argv' \
        "with timeout of ${CONFIG[osa_timeout]} seconds" \
        'tell application "Tunnelblick" to disconnect (item 1 of argv)' \
        'end timeout' \
        'end run' -- "$connection_name" >/dev/null

    # Wait for it to become idle, on the wall clock
    while (( SECONDS < deadline )); do
        conn_status=$(get_connection_state "$connection_name")
        log "debug" "Status: ${conn_status:-no answer} (waited $((SECONDS - started))s)"
        if is_idle_state "$conn_status"; then
            log "info" "Successfully disconnected from '$connection_name'"
            return $SUCCESS
        fi
        sleep ${CONFIG[poll_interval]}
    done

    log "error" "Disconnection timed out after ${CONFIG[timeout]} seconds (last state: ${conn_status:-no answer})"
    return $ERR_OPERATION_TIMEOUT
}

# Function to toggle connection state
function toggle_vpn() {
    local connection_name="$1"

    ensure_tunnelblick_running || return $?

    # Check if connection exists
    connection_exists "$connection_name" || {
        log "error" "Connection '$connection_name' not found"
        return $ERR_CONNECTION_NOT_FOUND
    }

    # Check current status
    local conn_state=$(get_connection_state "$connection_name")

    if is_idle_state "$conn_state"; then
        log "info" "Connection '$connection_name' is not connected, connecting..."
        connect_vpn "$connection_name"
        return $?
    else
        log "info" "Connection '$connection_name' is ${conn_state:-in an unknown state}, disconnecting..."
        disconnect_vpn "$connection_name"
        return $?
    fi
}

# Parse command line options
while [[ $# -gt 0 ]]; do
    case "$1" in
        -t|--timeout)
            if [[ $2 =~ ^[0-9]+$ ]]; then
                CONFIG[timeout]=$2
                shift 2
            else
                log "error" "Timeout must be a number"
                exit $ERR_INVALID_ARGS
            fi
            ;;
        -p|--poll)
            if [[ $2 =~ ^[0-9]+$ && $2 -gt 0 ]]; then
                CONFIG[poll_interval]=$2
                shift 2
            else
                log "error" "Poll interval must be a whole number above 0"
                exit $ERR_INVALID_ARGS
            fi
            ;;
        -v|--verbose)
            CONFIG[verbose]=1
            shift
            ;;
        -q|--quiet)
            CONFIG[quiet]=1
            shift
            ;;
        -h|--help)
            show_help
            exit $SUCCESS
            ;;
        -*)
            log "error" "Unknown option: $1"
            show_help
            exit $ERR_INVALID_ARGS
            ;;
        *)
            break
            ;;
    esac
done

# Check for command
if [[ $# -lt 1 ]]; then
    log "error" "Command required"
    show_help
    exit $ERR_INVALID_ARGS
fi

# Process command
command="$1"
shift

case "$command" in
    list)
        list_connections
        exit $?
        ;;
    status)
        show_status "$1"
        exit $?
        ;;
    connect)
        if [[ -z "$1" ]]; then
            log "error" "Connection name required for 'connect' command"
            exit $ERR_INVALID_ARGS
        fi
        connect_vpn "$1"
        exit $?
        ;;
    disconnect)
        disconnect_vpn "$1"
        exit $?
        ;;
    toggle)
        if [[ -z "$1" ]]; then
            log "error" "Connection name required for 'toggle' command"
            exit $ERR_INVALID_ARGS
        fi
        toggle_vpn "$1"
        exit $?
        ;;
    check|reconnect)
        if [[ -z "$1" ]]; then
            log "error" "Connection name required for '$command' command"
            exit $ERR_INVALID_ARGS
        fi
        if [[ "$command" == check ]]; then check_connection "$1"; else reconnect_vpn "$1"; fi
        exit $?
        ;;
    monitor)
        if [[ -z "$1" ]]; then
            log "error" "Connection name required for 'monitor' command"
            exit $ERR_INVALID_ARGS
        fi
        monitor_connection "$1"
        exit $?
        ;;
    *)
        log "error" "Unknown command: $command"
        show_help
        exit $ERR_INVALID_ARGS
        ;;
esac
