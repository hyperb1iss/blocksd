# Configuration

blocksd uses a TOML configuration file for daemon settings. Everything works out of the box with sensible defaults, so configuration is entirely optional. Use it to disable the web UI, change the socket path, or adjust scan and keepalive timing.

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
# Discovery and keepalive timing
scan_interval = 1.5            # seconds between MIDI port scans (0.2 to 5.0)
ping_interval_master = 0.4     # keepalive ping to USB master, seconds (0.2 to 2.3)
ping_interval_dna = 1.666      # keepalive ping to DNA-connected blocks, seconds (0.2 to 2.3)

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

The defaults match ROLI's own host software, and most setups never need to change them. The limits come from the firmware: a device leaves API mode after 5 seconds without a ping. The daemon refuses to start with a value outside its range and names the setting.

**`scan_interval`** is the time between checks for connected or removed USB devices, from 0.2 to 5.0 seconds. A longer interval means less background work, and a newly connected device takes up to that long to appear. Blocks run on battery, so one moved to another USB port keeps its session if a scan finds it within the firmware's 5-second limit.

A cable unplugged and reconnected between two scans looks unchanged to the next one. The daemon notices when the device stops answering, and reopens the connection after 10 to 15 seconds.

**`ping_interval_master`** and **`ping_interval_dna`** set how often the daemon pings the USB block and the blocks attached to it by DNA connector, from 0.2 to 2.3 seconds. A shorter interval gives a device more chances to hear a ping when a connection drops messages. The upper limit keeps a device connected when a single ping is lost. Pings are checked every 200 ms, so each one goes out up to 200 ms after it is due.

The daemon treats a device as gone after 6 seconds without an answer. That value is fixed because it has to outlast the firmware's 5-second timeout. Earlier releases accepted an `api_ping_timeout` setting but ignored it; the setting is gone, and files that still contain it load normally.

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
