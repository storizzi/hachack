# Changelog

## [0.2.0] - 2026-12-17

### Added

- Read-only database replica: `HACClient.execute_groovy_script(script, replica=True)` and `"replica": true` on `POST /execute_groovy` run a read-only Groovy script on the read-only replica, in a thread of its own (HAC's transaction keeps its own thread on the primary). The output says which data source the script ran on. Where a replica is configured but not in use, the script is not run. Combining it with `commit=True` is refused. See `read_replica.py`.
- `tunnelblick.zsh check` and `reconnect`; `connect` reconnects a connection that shows CONNECTED but can't resolve names.
- The API's VPN ON reconnects such a connection instead of reporting it on, and `VPN_WATCH` reconnects watched connections when they go dead.
- Tests (`tests/`, pytest): the replica wrapper (including a Groovy compiler parse), client and API, the API's VPN operations, and `tunnelblick.zsh` against a fake Tunnelblick.

### Fixed

- `tunnelblick.zsh disconnect` waited out its whole timeout: Tunnelblick's idle state is `EXITING`, which the script treated as "still disconnecting". It also sent a disconnect to connections that were already idle, and reported connections part way up (`CONNECTING`, `RECONNECTING`, ...) as already disconnected.
- `tunnelblick.zsh` could hang: AppleScript calls had no time limit, and waits counted poll intervals instead of real time. Every call now has a hard limit (`TUNNELBLICK_OSA_TIMEOUT`).
- `tunnelblick.zsh connect` failed straight away when Tunnelblick still read `EXITING` just after the connect command.
- `tunnelblick.zsh disconnect` with no connection name now disconnects every active connection, as documented.
- `tunnelblick.zsh` matched connection names as substrings (`g` matched `gd`), and a name with a double quote broke the AppleScript.
- API: when the API turned the VPN on, the automatic turn-off (`timeout`, default `VPN_TIMEOUT`) never happened: the operation cancelled itself and reported `cancelled`, and the VPN stayed on. It now turns off after the timeout. **Behaviour change:** callers that relied on the VPN staying on should pass `timeout=0`.
- API: VPN script calls had no time limit; a stuck script now gets killed. Disconnect attempts pass their step timeout to the script.
- API: `GET /vpn` reports `changing` for a connection part way up or down, instead of `off`.
- API and client: with no `HAC_TIMEOUT`, HAC requests had no timeout and could wait for ever; they now default to 30s (API) / 60s (client).
- Client: a failed Groovy script's `outputText` is kept alongside its stack trace.
- API: a failed ImpEx import whose client returned nothing raised a 500 instead of returning the failure.
- README-api: the VPN endpoints are `/vpn`, not `/vpn-service`; the health check is `/`, not `/ping`; response examples now match the API.

## [0.1.1] - 2026-02-12

- VPN reliability fixes; see [VERSIONS.md](VERSIONS.md). Not tagged.

## [0.1.0] - 2025-11-14

- Initial public release.