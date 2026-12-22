# Configuration

blocksd uses a TOML configuration file for daemon settings. Everything works out of the box with sensible defaults, so configuration is entirely optional. Use it to disable the web UI or change the socket path. Discovery and keepalive timing fields are currently parsed but are not connected to the runtime.

## Config File Location

blocksd checks two paths on startup, in order of priority:

| Priority | Path                            | Typical Use          |
| -------- | ------------------------------- | -------------------- |
| 1        | `~/.config/blocksd/config.toml` | Per-user settings    |
| 2        | `/etc/blocksd/config.toml`      | System-wide defaults |

Only the first existing file is loaded; user and system settings are not merged. A missing explicit path falls back to normal discovery. You can pass an explicit path with `--config`:

```bash
blocksd run --config /path/to/config.toml
```

On macOS, `~/Library/Application Support/blocksd/config.toml` takes priority over the two paths above. Existing `~/.config/blocksd/config.toml` files remain usable as a fallback.

## Example Configuration

All settings live under a `[daemon]` section. Here's a fully annotated example showing every field at its default value:

```toml
[daemon]
# Parsed timing fields (currently not applied to the runtime)
scan_interval = 1.5            # seconds between MIDI port scans
ping_interval_master = 0.4     # keepalive ping to USB master (seconds)
ping_interval_dna = 1.666      # keepalive ping to DNA-connected blocks (seconds)
api_ping_timeout = 6.0         # seconds before declaring a device dead

# Logging
verbose = false                # true = debug logging (same as -v flag)

# Unix socket API
api_enabled = true             # start the socket API server
api_socket = ""                # empty = $XDG_RUNTIME_DIR/blocksd/blocksd.sock

# Web dashboard
web_enabled = true             # start HTTP + WebSocket server
web_host = "127.0.0.1"        # bind address
web_port = 9010                # HTTP / WebSocket port
web_allowed_origins = []       # trusted app origins
```

## Settings Reference

### Device Discovery

The schema accepts `scan_interval`, `ping_interval_master`, `ping_interval_dna`, and `api_ping_timeout`, but the daemon does not pass these values into the topology runtime. Changing them currently has no effect. Runtime constants use 1.5-second scans, 400ms master pings, 1666ms DNA pings, and a 6-second host ACK timeout. The firmware's separate API mode timeout is 5 seconds.

### Logging

**`verbose`** enables debug-level logging, which includes protocol-level details like SysEx packet traces. Equivalent to passing `-v` on the command line. The CLI flag overrides this setting.

### Unix Socket API

**`api_enabled`** controls whether the Unix socket server starts with the daemon. When enabled, external clients can connect to discover devices, stream LED frames, and subscribe to touch/button events.

**`api_socket`** overrides the socket path. On Linux, blocksd creates the socket at `$XDG_RUNTIME_DIR/blocksd/blocksd.sock`, falling back to `/tmp/blocksd/blocksd.sock` if `XDG_RUNTIME_DIR` is not set. On macOS, the default is `/tmp/blocksd-<uid>/blocksd.sock` in a directory owned by the current user with mode `0700`. A short path avoids the Unix socket address limit even when macOS provides a long temporary directory path.

### Web Dashboard

**`web_enabled`** starts the HTTP and WebSocket servers alongside the daemon. Defaults to `true`, so `blocksd run` serves the web UI unless disabled. Use `blocksd ui` to open the running dashboard, or `blocksd ui --no-browser` to print its URL.

**`web_host`** and **`web_port`** control the server binding. The default `127.0.0.1:9010` only accepts local connections.

**`web_allowed_origins`** lets desktop apps with their own origin use the WebSocket API. For example, set `web_allowed_origins = ["keylight://app"]` for Keylight. Entries must match the app's `Origin` header exactly; there are no wildcards. Only list origins you trust to control your devices, and never list `null`, which any website can send from a sandboxed frame.

::: warning
Setting `web_host` to `0.0.0.0` exposes your device controls to the entire network. There is no authentication layer.
:::

## Command-Line Overrides

The `-v` flag enables verbose logging. Device commands use the running daemon; `ui` does not replace its host or port settings.

```bash
blocksd run -v                         # enable debug logging
blocksd run --config my.toml           # choose daemon settings
blocksd ui --no-browser                # print the dashboard URL
blocksd --socket /path/to/blocksd.sock status
```

## Environment Variables

On Linux, blocksd respects the runtime directory environment variable below. macOS uses the per-user socket path described above instead.

| Variable          | Default | Used For              |
| ----------------- | ------- | --------------------- |
| `XDG_RUNTIME_DIR` | `/tmp`  | Unix socket directory |
