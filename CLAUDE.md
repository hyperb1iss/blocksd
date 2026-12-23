# blocksd: ROLI Blocks Linux Daemon

## Project Overview

Linux daemon that implements the ROLI Blocks protocol to keep devices alive, control LEDs, and manage topology. ROLI devices require an active host-side handshake over MIDI SysEx to enter "API mode": without it, they show a "searching" animation and eventually power off.

**Stack:** Python 3.13+, asyncio, python-rtmidi, Typer, Rich, Pydantic
**Package Manager:** uv
**Linter:** ruff
**Type Checker:** ty

## Architecture

```
daemon.py                 asyncio main loop, signal handling
  └─ TopologyManager      polls MIDI ports every 1.5s
       └─ DeviceGroup     per-USB lifecycle (serial → topology → API mode → ping)
            └─ MidiConnection   python-rtmidi wrapper (send/receive SysEx)
                 └─ protocol/*   pure protocol logic (packing, builder, decoder)
```

## ROLI Blocks Protocol Reference

### SysEx Framing

All BLOCKS protocol messages are MIDI SysEx:

```
F0 00 21 10 77 [deviceIndex] [7-bit packed payload] [checksum] F7
│  │           │  │                                  │
│  │           │  └ lower 6 bits = topology index    └ payload checksum & 0x7F
│  │           │    bit 6: 0=host→device, 1=device→host
│  │           └ BLOCKS product byte
│  └ ROLI manufacturer ID
└ SysEx start
```

### Checksum Calculation

```python
def calculate_checksum(data: bytes) -> int:
    checksum = len(data) & 0xFF
    for byte in data:
        checksum = (checksum + (checksum * 2 + byte)) & 0xFF
    return checksum & 0x7F
```

### 7-Bit Packing

Payload bits are packed LSB-first across 7-bit bytes (bit 7 always 0 for MIDI safety). When a value spans byte boundaries, low bits fill the current byte remainder, high bits continue in the next byte's low bits.

### Serial Number Request (separate SysEx format)

- **Request:** `F0 00 21 10 78 3F F7`
- **Response header:** `F0 00 21 10 78`
- Response contains MAC prefix `48:B6:20:` followed by 16-char serial
- Serial prefixes identify device type:
  - `LPB`/`LPM` = Lightpad Block
  - `SBB` = Seaboard Block
  - `LKB` = LUMI Keys Block
  - `LIC` = Live Block
  - `LOC` = Loop Block
  - `DCB` = Developer Control Block
  - `TCB` = Touch Block

### USB Device IDs (Vendor `0x2AF4`)

| PID      | Device              |
| -------- | ------------------- |
| `0x0100` | Seaboard (original) |
| `0x0200` | Seaboard RISE 25    |
| `0x0210` | Seaboard RISE 49    |
| `0x0700` | Seaboard Block      |
| `0x0900` | Lightpad Block      |
| `0x0E00` | LUMI Keys / Piano M |
| `0x0F00` | ROLI Piano (49-key) |
| `0x1000` | ROLI Airwave Pedal  |

### Protocol Constants

```
ROLI_SYSEX_HEADER     = F0 00 21 10 77
SERIAL_DUMP_REQUEST   = F0 00 21 10 78 3F F7
SERIAL_RESPONSE_HDR   = F0 00 21 10 78
RESET_MASTER          = F0 00 21 10 49 F7
PROTOCOL_VERSION      = 1
TOPOLOGY_INDEX_BROADCAST = 63
API_MODE_PING_TIMEOUT_MS = 5000
```

### Message Types: Device → Host

| ID     | Name                   | Payload                                         |
| ------ | ---------------------- | ----------------------------------------------- |
| `0x01` | deviceTopology         | 7b deviceCount, 8b connectionCount, then blocks |
| `0x02` | packetACK              | 10b packetCounter                               |
| `0x03` | firmwareUpdateACK      | 7b code, 32b detail                             |
| `0x04` | deviceTopologyExtend   | continuation of topology                        |
| `0x05` | deviceTopologyEnd      | signals end of multi-packet topology            |
| `0x06` | deviceVersion          | index + version string                          |
| `0x07` | deviceName             | index + name string                             |
| `0x10` | touchStart             | 5b timeOffset, 5b touchIdx, 12b x, 12b y, 8b z  |
| `0x11` | touchMove              | same as touchStart                              |
| `0x12` | touchEnd               | same as touchStart                              |
| `0x13` | touchStartWithVelocity | + 8b vx, 8b vy, 8b vz                           |
| `0x14` | touchMoveWithVelocity  | + velocity                                      |
| `0x15` | touchEndWithVelocity   | + velocity                                      |
| `0x18` | configMessage          | config command + data                           |
| `0x20` | controlButtonDown      | 5b timeOffset, 12b buttonID                     |
| `0x21` | controlButtonUp        | 5b timeOffset, 12b buttonID                     |
| `0x28` | programEventMessage    | 3 × 32b integers                                |
| `0x30` | logMessage             | string data                                     |

### Message Types: Host → Device

| ID     | Name                 | Payload                            |
| ------ | -------------------- | ---------------------------------- |
| `0x01` | deviceCommandMessage | 9b command (see Device Commands)   |
| `0x02` | sharedDataChange     | 16b packetIndex + data change cmds |
| `0x03` | programEventMessage  | 3 × 32b integers                   |
| `0x04` | firmwareUpdatePacket | 7b size + 7-bit encoded data       |
| `0x10` | configMessage        | 4b configCmd + item + value        |
| `0x11` | factoryReset         | (no payload)                       |
| `0x12` | blockReset           | (no payload)                       |
| `0x20` | setName              | 7b length + 7-bit chars            |

### Device Commands (inside deviceCommandMessage)

| ID     | Name                   |
| ------ | ---------------------- |
| `0x00` | beginAPIMode           |
| `0x01` | requestTopologyMessage |
| `0x02` | endAPIMode             |
| `0x03` | ping                   |
| `0x04` | debugMode              |
| `0x05` | saveProgramAsDefault   |

### Config Commands

| ID     | Name               |
| ------ | ------------------ |
| `0x00` | setConfig          |
| `0x01` | requestConfig      |
| `0x02` | requestFactorySync |
| `0x03` | requestUserSync    |
| `0x04` | updateConfig       |
| `0x05` | updateUserConfig   |
| `0x06` | setConfigState     |
| `0x07` | factorySyncEnd     |
| `0x08` | clusterConfigSync  |
| `0x09` | factorySyncReset   |

### Data Change Commands (for sharedDataChange / program upload)

| ID  | Name                     | Extra bits                  |
| --- | ------------------------ | --------------------------- |
| `0` | endOfPacket              | none                        |
| `1` | endOfChanges             | none                        |
| `2` | skipBytesFew             | 4b count                    |
| `3` | skipBytesMany            | 8b count                    |
| `4` | setSequenceOfBytes       | (8b value + 1b continues)×N |
| `5` | setFewBytesWithValue     | 4b count + 8b value         |
| `6` | setFewBytesWithLastValue | 4b count                    |
| `7` | setManyBytesWithValue    | 8b count + 8b value         |

### Topology Packet Format

Device info block (per device in topology):

- 16 × 7-bit chars: serial number
- 5 bits: battery level
- 1 bit: battery charging

Connection info block:

- 7 bits: device1 topology index
- 5 bits: device1 port (clockwise from top-left)
- 7 bits: device2 topology index
- 5 bits: device2 port

Max 6 devices and 24 connections per topology packet. Use extend/end for larger topologies.

### Connection Lifecycle (from roli_ConnectedDeviceGroup.cpp)

```
1. Scan MIDI ports for names containing "BLOCK" or "Block"
2. Open matched in/out pair
3. Send serial dump: F0 00 21 10 78 3F F7 (retry every 300ms)
4. Parse serial from response (find "48:B6:20:", skip MAC, read 16 chars)
5. Send requestTopologyMessage (cmd 0x01) to device index 0
6. Parse topology response → build device list
7. For each device not yet in API mode:
   a. Send endAPIMode (cmd 0x02) — reset stale state
   b. Send beginAPIMode (cmd 0x00) — enter rich protocol
8. Ping loop:
   - Master block: ping every ~400ms
   - DNA-connected blocks: ping every ~1666ms
   - Device timeout: 5000ms without ping → falls back to MPE mode
9. On ACK received: update ping timer for that device
10. On topology change: re-request topology
11. On disconnect: destroy group, emit device-removed
```

### Bit Sizes Reference

| Field              | Bits |
| ------------------ | ---- |
| MessageType        | 7    |
| ProtocolVersion    | 8    |
| PacketTimestamp    | 32   |
| TimestampOffset    | 5    |
| TopologyIndex      | 7    |
| DeviceCount        | 7    |
| ConnectionCount    | 8    |
| BatteryLevel       | 5    |
| BatteryCharging    | 1    |
| ConnectorPort      | 5    |
| TouchIndex         | 5    |
| TouchPosition.x    | 12   |
| TouchPosition.y    | 12   |
| TouchPosition.z    | 8    |
| TouchVelocity.v\*  | 8    |
| DeviceCommand      | 9    |
| ConfigCommand      | 4    |
| ConfigItemIndex    | 8    |
| ConfigItemValue    | 32   |
| ControlButtonID    | 12   |
| PacketCounter      | 10   |
| PacketIndex        | 16   |
| DataChangeCommand  | 3    |
| ByteCountFew       | 4    |
| ByteCountMany      | 8    |
| ByteValue          | 8    |
| ByteSequenceCont   | 1    |
| FirmwareUpdateACK  | 7    |
| FirmwareUpdateDtl  | 32   |
| FirmwareUpdateSize | 7    |

### Device Memory Sizes

| Device Type   | Program + Heap | Stack |
| ------------- | -------------- | ----- |
| Pad Block     | 7200 bytes     | 800   |
| Control Block | 3000 bytes     | 800   |

## Key Reference Files

Protocol source (cloned to `~/Downloads/roli-extracted/roli_blocks_basics/`):

- `protocol/roli_BitPackingUtilities.h`: 7-bit packing algorithm (CRITICAL to port correctly)
- `protocol/roli_BlocksProtocolDefinitions.h`: all enums, constants, bit sizes
- `protocol/roli_HostPacketBuilder.h`: host→device packet construction
- `protocol/roli_HostPacketDecoder.h`: device→host packet parsing
- `protocol/roli_BlockModels.h`: device type definitions and capabilities
- `topology/internal/roli_ConnectedDeviceGroup.cpp`: full device lifecycle state machine
- `topology/internal/roli_BlockSerialReader.cpp`: serial number request/parse
- `topology/internal/roli_MIDIDeviceDetector.cpp`: MIDI port scanning/matching
- `topology/internal/roli_Detector.cpp`: top-level detection loop
- `topology/internal/roli_MidiDeviceConnection.cpp`: MIDI I/O wrapper

Extracted ROLI Connect installer (`~/Downloads/roli-extracted/`):

- `rpkg-driver/`: Windows driver package (reference only)
- `midi-driver/DriverINF`: USB VID/PID mapping
- `app-asar-unpacked/`: Electron app source (minified JS)
- `app/resources/app/resources/extra/firmware/default/*.littlefoot`: device firmware

## Current Implementation and Checks

Protocol, device, topology, daemon, API, CLI, and dashboard layers are implemented. API transports share validation in `api/commands.py`; each server owns its subscriptions and brightness state. The daemon owns background task shutdown and partial-startup cleanup.

CLI commands live in `cli/app.py`, `cli/led.py`, `cli/config.py`, and `cli/install.py`. Device commands use cli/client.py to connect to the running daemon. The ui command opens its reported dashboard URL. Config writes wait for matching device readback; no CLI command except run starts a hardware lifecycle.

The optional Linux tray (`cli/tray.py` starts the `tray/` package) is another client of the running daemon; its `dbus-fast` dependency stays in the `tray` extra.

LED programs load on the first frame. Wait for complete program ACK, then a matching nonce reply from handleMessage before publishing pixels (firmware initialisation can clear preloaded pixel data). Both renderers disable the status overlay; the LUMI renderer retains default musical handling with setUseDefaultKeyHandler(true, false). Visible RGB patterns were confirmed on Lightpad M 1.1.0 and LUMI 1.3.9; live MIDI/MPE preservation and sustained timing remain unverified. Accepted API frames confirm daemon acceptance, not visible rendering. `scan_interval` and the two ping intervals reach the topology runtime and are range-checked at startup.

A topology lists devices before they answer; `DeviceInfo.ready` says whether commands can reach one. When four topology requests in a row go unanswered and no device answers pings either, the group fails and the next scan reopens the port. The manager keeps a failed group until then, so its devices stay listed as not ready. A settings list counts as complete only when seen undamaged from factorySyncReset to factorySyncEnd, and presets are saved only from a complete list.

Use `just install` for locked Python, dashboard, and documentation dependencies. Run `just check` for Python lint/types/tests, dashboard checks, documentation build, and installed-wheel verification. Dashboard and docs use pnpm. See CONTRIBUTING.md for individual commands and release requirements.

## Critical Implementation Notes

- **7-bit packing is the #1 risk**: must be tested exhaustively with round-trips and golden vectors from the C++ implementation
- **Ping timing is critical**: 5000ms timeout means we need reliable <400ms ping intervals. Use dedicated asyncio tasks, not shared timers
- **rtmidi callbacks arrive on a separate thread**: marshal to asyncio via `loop.call_soon_threadsafe()` or `asyncio.Queue`
- **ALSA handles multi-client MIDI natively**: we don't block DAW access
- **Device detection**: match MIDI port names containing "BLOCK" or "Block" and pair normalized input/output names; no sysfs fallback exists
- **Incoming packet processing**: strip SysEx header (5 bytes), first byte after header is device index, remaining bytes are payload + checksum (last byte). Validate checksum on payload bytes, then create `Packed7BitReader` from payload (excluding checksum)
