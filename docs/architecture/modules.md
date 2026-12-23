# Module Structure

Each module in blocksd has a clear responsibility and minimal coupling to its neighbors. This page documents what lives where and why.

## protocol/

The protocol package is the foundation. It contains pure encoding and decoding functions plus stateful packing buffers and remote heap tracking, with no I/O.

### `constants.py`

All protocol enums, SysEx headers, USB product IDs, message type definitions, device commands, config commands, and bit size declarations. This is the single source of truth for protocol constants.

### `checksum.py`

The SysEx checksum algorithm: seed with data length, iterate with `checksum = checksum * 3 + byte`, mask to 7 bits.

### `packing.py`

The 7-bit packing engine. Provides `Packed7BitWriter` (for building outbound messages) and `Packed7BitReader` (for parsing inbound messages). Values are packed LSB-first, spanning byte boundaries as needed.

This is the highest-risk module in the codebase. Incorrect packing produces packets that the device silently ignores or misinterprets. It has extensive property-based tests using Hypothesis.

### `builder.py`

Constructs host-to-device packets. Takes message type, device index, and payload fields; returns a complete SysEx byte sequence including header, packed payload, checksum, and framing.

### `decoder.py`

Parses device-to-host packets. Strips SysEx framing, validates checksum, and decodes the 7-bit packed payload into structured message objects. Handles all device-to-host message types including topology, touch events, button events, ACKs, and config messages.

### `serial.py`

Serial number request/response handling. Builds the serial dump request packet and parses the response to extract the 16-character serial number.

### `data_change.py`

SharedDataChange encoder. Computes the diff between current and target heap state, then encodes it as a compact sequence of skip, set, and RLE commands. This is how LED pixel data and LittleFoot programs are uploaded to the device.

### `remote_heap.py`

ACK-tracked heap manager. Maintains the daemon-side view of what the device's heap contains, tracks in-flight data change packets, handles retransmission on timeout, and coalesces rapid updates into the latest target state.

## device/

### `models.py`

Device state models: the `BlockType` enum and dataclasses including `DeviceInfo`, `TouchEvent`, `ButtonEvent`, and `DeviceConnection`.

### `connection.py`

The python-rtmidi to asyncio bridge. Wraps MIDI input/output with a callback that marshals incoming SysEx messages to the event loop. Provides synchronous sends and asynchronous receives for the rest of the codebase.

### `registry.py`

Maps serial number prefixes to `BlockType` values. Used during device identification to determine what kind of block we're talking to.

### `config_ids.py`

SDK system configuration IDs and their names, displayed by `blocksd config list`. Config synchronization and API requests use numeric IDs directly.

### `settings.py`

Labels, groups, and value types for system settings, and validation against the ranges a device reports. The dashboard builds its controls from this.

### `coremidi.py`

Stable CoreMIDI port identity on macOS, where RtMidi's port numbers shift as devices come and go.

## topology/

### `detector.py`

MIDI port scanning. Polls the system's MIDI ports looking for names that match ROLI's naming convention. Pairs inputs and outputs by normalized name and occurrence; it does not inspect USB IDs.

### `device_group.py`

The big state machine. Manages the full lifecycle of a USB-connected device group: serial request, topology parsing, API mode activation, keepalive ping loop, touch/button event handling, and cleanup on disconnect. This is where most of the protocol complexity lives.

### `manager.py`

The TopologyManager orchestrates DeviceGroups. It runs the 1.5-second scan loop, creates DeviceGroups for new connections, and destroys them when connections are lost. It's the entry point that `daemon.py` calls.

## api/

### `commands.py`

Shared JSON and binary command handling for both transports. Each server has its own subscription and brightness state; validation and dispatch use one implementation.

### `server.py`

The API server entry point. Creates and manages the Unix socket server and optionally the WebSocket/HTTP server. Handles client connections, request routing, and LED frame dispatch.

### `protocol.py`

NDJSON and binary frame parsing/serialization. Distinguishes between binary frames (first byte `0xBD`) and JSON messages. Handles request/response mapping.

### `events.py`

EventBroadcaster. Pushes device, touch, and button events to subscribed clients. Manages per-client bounded queues and drops slow consumers to prevent server blocking.

### `unix_socket.py`

Ownership of the socket path. A lock on `<socket>.lock` decides which daemon may bind it, so two daemons starting together cannot remove each other's socket. A socket left by a crash is replaced; one that still answers is not.

### `http.py`

Responses for plain HTTP requests: the web dashboard's built static files, and the origin check for WebSocket upgrades. The `websockets` library parses requests and speaks the WebSocket protocol.

## led/

### `bitmap.py`

The RGB565 LED grid. Provides a 15x15 pixel buffer with color conversion (RGB888 to RGB565), individual pixel access, and full-frame operations. Includes a `Color` type for hex color parsing.

### `patterns.py`

Built-in LED pattern generators: solid fill, horizontal/vertical gradient, rainbow, and checkerboard. Each generator modifies the supplied grid.

### `program.py` and `buffered_program.py`

Bring a renderer up on a device and publish frames to it. They wait for the renderer to answer a challenge before sending pixels, and swap complete Lightpad frames between its two banks.

## littlefoot/

### `opcodes.py`

LittleFoot VM opcode values and operand widths from the ROLI SDK. Renderer execution has been checked against the upstream VM; older illegal-instruction reports were reproduced as incorrect host-side jump addresses.

### `assembler.py`

Bytecode assembler with program-relative label resolution and the SDK native signature hash. Converts assembly instructions into LittleFoot program binaries with a header, function table, and checksum.

### `programs.py`

The 474-byte Lightpad renderer paints from a 900-byte heap that holds two RGB565 frames, so a half-sent frame is never shown. The 144-byte LUMI renderer in `keys.py` reads a 48-byte heap and paints each key while preserving the default musical handler. Both initialise the display and answer host execution challenges before the host publishes pixel data.

### `compiler.py`, `source.py`, `upload.py`

Compile `.littlefoot` source with the bundled vendor compiler, resolve its includes and metadata defaults, and track the upload.

## cli/

### `app.py`

The main Typer application. Defines `run`, `ui`, and `status`, and registers `install`, `uninstall`, and the `led`, `config`, and `program` groups.

### `client.py`

The connection every device command uses to reach the running daemon: the Unix socket on Linux and macOS, the WebSocket on Windows. It also picks the device when `--device` is omitted.

### `led.py`, `config.py`, `program.py`

Lighting, settings, and LittleFoot commands. They are clients of the running daemon and never open a MIDI port.

### `install.py` and `launchd.py`

Install and remove the background service: a systemd user service with udev rules on Linux, or a LaunchAgent on macOS.

### `tray.py` and the `tray/` package

The optional Linux tray companion, a client of the running daemon: `state.py` decides what the menu says, `sni.py` serves it over D-Bus, and `app.py` connects both to the daemon and its service.

## Other Modules

### `daemon.py`

The asyncio main loop. Creates the TopologyManager, starts the API server, handles signals (SIGINT, SIGTERM), and manages the sd_notify lifecycle. Owns and joins the manager, shutdown waiter and watchdog tasks, and unwinds partially initialized servers when startup fails.

### `config/schema.py` and `config/loader.py`

Pydantic-based configuration schema and TOML file loader. Parses settings into DaemonConfig and refuses values outside their documented range.

### `config/presets.py`

Named snapshots of a device's settings, saved atomically, and the optional restore when a device connects.

### `paths.py`

Where configuration and the local socket live on each platform.

### `sdnotify.py`

Lightweight systemd notification client. Sends `READY=1`, `WATCHDOG=1`, and status updates over the sd_notify socket without any external dependencies.
