# Tunnelblick Control Script

A powerful zsh script for controlling Tunnelblick VPN connections on macOS from the command line. The main script is [`tunnelblick.zsh`](tunnelblick.zsh).

## Features

- List all available VPN connections with their status
- Connect to VPN connections with status monitoring
- Disconnect from individual or all active VPN connections
- Toggle connection state (connect if disconnected, disconnect if connected)
- Monitor connection status in real-time
- Configurable timeouts and polling intervals
- Verbose and quiet output modes
- Proper exit codes for use in automation
- Exact state and name matching (`g` does not match `gd`; DISCONNECTED does not match CONNECTED)
- Never hangs: every AppleScript call has a hard time limit, and every wait runs on the wall clock
- Names with quotes or other special characters are passed to Tunnelblick safely

## Tunnelblick States

Tunnelblick reports a connection that is not connected as `EXITING`: that is its idle state, not a
transition. `CONNECTED` means up, and anything else (`CONNECTING`, `WAIT`, `AUTH`, `GET_CONFIG`,
`ASSIGN_IP`, `ADD_ROUTES`, `RECONNECTING`, `SLEEP`, ...) is on the way up or down.

- `disconnect` sends the disconnect for any state that is not idle, and succeeds once the state is `EXITING`.
- `connect` waits for `CONNECTED`. Just after the connect command the state can still read `EXITING`, so
  that counts as a failure only once the connection has started and dropped back to idle, or has not
  started within `TUNNELBLICK_START_GRACE` seconds.

## Requirements

- macOS with Tunnelblick installed
- zsh shell (default on modern macOS)

## Installation

1. Download the script:
   ```
   curl -O https://raw.githubusercontent.com/yourusername/tunnelblick-control/main/tunnelblick.zsh
   ```

2. Make it executable:
   ```
   chmod +x tunnelblick.zsh
   ```

3. Optionally, move it to a directory in your PATH for easier access:
   ```
   mv tunnelblick.zsh /usr/local/bin/tunnelblick
   ```

## Usage

```
./tunnelblick.zsh [options] command [connection_name]
```

### Commands

- `list` - List all available connections with status
- `status [connection]` - Show status of all or a specific connection
- `connect <connection>` - Connect to a VPN with status polling; a connection that shows CONNECTED but can't resolve names is reconnected
- `disconnect [connection]` - Disconnect from a VPN (waits for full DISCONNECTED state) or all active VPNs if none specified
- `toggle <connection>` - Toggle connection state
- `monitor <connection>` - Continuously monitor connection status
- `check <connection>` - Whether the connection is usable: connected, and names resolve through it
- `reconnect <connection>` - Disconnect, then connect again

A tunnel can die while Tunnelblick still shows it CONNECTED (often after the Mac wakes): every
DNS lookup then fails. `check` and `connect` detect this by resolving `$TUNNELBLICK_HEALTH_HOST`
(default `www.apple.com`).

### Options

- `-t, --timeout SEC` - Set timeout for operations (default: 30s)
- `-p, --poll SEC` - Set polling interval (default: 1s)
- `-v, --verbose` - Enable verbose output for debugging
- `-q, --quiet` - Enable quiet mode with minimal output
- `-h, --help` - Show help message

## Examples

```bash
# List all available connections
./tunnelblick.zsh list

# Show status of a specific connection
./tunnelblick.zsh status "Work VPN"

# Connect to a VPN with 60 second timeout
./tunnelblick.zsh -t 60 connect "Work VPN"

# Disconnect from a VPN with verbose logging
./tunnelblick.zsh --verbose disconnect "Work VPN"

# Disconnect all active connections
./tunnelblick.zsh disconnect

# Toggle a connection with minimal output
./tunnelblick.zsh -q toggle "Personal VPN"

# Monitor a connection's status continuously
./tunnelblick.zsh monitor "Work VPN"
```

## Exit Codes

The script uses these exit codes for proper error handling in automation:

- `0`: Success
- `1`: Invalid arguments
- `2`: Connection not found
- `3`: Tunnelblick not running
- `4`: Operation timeout
- `5`: Operation failed
- `6`: Connected, but names don't resolve (`check`)
- `7`: Not connected (`check`)

## Automation Examples

### Connect to VPN and execute commands only if connected

```bash
#!/bin/zsh
if ./tunnelblick.zsh -q connect "Work VPN"; then
  echo "Connected to VPN, executing secure operations..."
  # Run commands that require VPN
  # ...
  # Disconnect when done
  ./tunnelblick.zsh disconnect "Work VPN"
else
  echo "Failed to connect to VPN"
  exit 1
fi
```

### SSH with automatic VPN

```bash
#!/bin/zsh
HOST="internal-server.company.local"

# Try to connect directly first
if ssh -o ConnectTimeout=5 $HOST echo "Connection test"; then
  # Direct connection works, proceed
  ssh $HOST
else
  # Direct connection failed, try via VPN
  echo "Direct connection failed, connecting via VPN..."
  
  if ./tunnelblick.zsh -q connect "Work VPN"; then
    echo "VPN connected, trying SSH again..."
    ssh $HOST
    
    echo "Disconnecting VPN..."
    ./tunnelblick.zsh disconnect "Work VPN"
  else
    echo "Failed to connect to VPN"
    exit 1
  fi
fi
```

## Troubleshooting

### Common Issues

- **Error: Connection not found**: Verify the exact connection name in Tunnelblick by running the `list` command
- **Operation timed out**: Increase timeout with `-t` option if your connections take longer to establish
- **Tunnelblick not running**: The script will try to launch Tunnelblick automatically, but make sure it's installed correctly
- **Tunnelblick does not answer**: Each AppleScript call gives up after `TUNNELBLICK_OSA_TIMEOUT` seconds (default 15) and is treated as no answer. The command keeps asking until its `-t` timeout, then exits with `4`
- **First use asks for permission**: macOS asks whether your terminal (or the API's Python) may control Tunnelblick. Until it is allowed, every call fails as "no answer"

### Environment Variables

| Variable | Meaning | Default |
| -------- | ------- | ------- |
| `TUNNELBLICK_HEALTH_HOST` | Name that must resolve while connected (`check`, `connect`) | `www.apple.com` |
| `TUNNELBLICK_OSA_TIMEOUT` | Most seconds one Tunnelblick AppleScript call may take | `15` |
| `TUNNELBLICK_START_GRACE` | Seconds a connect may stay idle before it counts as not started | `10` |

### Debugging

Run the script with the `-v` (verbose) flag to see detailed output:

```bash
./tunnelblick.zsh -v connect "Work VPN"
```

## License

MIT License

## Acknowledgments

- This script uses AppleScript to control Tunnelblick
- Inspired by the need for better command-line control of VPN connections on macOS

## Related Documentation

For additional resources and documentation, please refer to:

- [Main Project Documentation](README.md) - General project context and setup information for the Hac Hack project