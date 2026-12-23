# Supported Devices

blocksd recognizes a Block by the first three letters of its serial number. Recognizing one is not the same as having tested it, so the table keeps the two apart.

## Device Matrix

| Device                  | Serial starts with | USB product ID | Lighting       | Status   |
| ----------------------- | ------------------ | -------------- | -------------- | -------- |
| Lightpad Block          | `LPB`              | `0x0900`       | 15x15 RGB grid | Tested   |
| Lightpad Block M        | `LPM`              | `0x0900`       | 15x15 RGB grid | Tested   |
| LUMI Keys Block         | `LKB`              | `0x0E00`       | 24 key colors  | Tested   |
| ROLI Piano M            | `LKB`              | `0x0E00`       | 24 key colors  | Partly   |
| Seaboard Block          | `SBB`              | `0x0700`       | None           | Untested |
| Live Block              | `LIC`              | Unknown        | None           | Untested |
| Loop Block              | `LOC`              | Unknown        | None           | Untested |
| Developer Control Block | `DCB`              | Unknown        | None           | Untested |
| Touch Block             | `TCB`              | Unknown        | None           | Untested |

"None" means blocksd has no lighting for that Block, not that the Block has no lights.

These other ROLI products appear in the source for identification only. They are not Blocks, and blocksd does not claim to run them:

| Device              | USB product ID |
| ------------------- | -------------- |
| Seaboard RISE 25    | `0x0200`       |
| Seaboard RISE 49    | `0x0210`       |
| ROLI Piano (49-key) | `0x0F00`       |
| ROLI Airwave Pedal  | `0x1000`       |

## What "Tested" Means

**Tested** means someone has reported it working on hardware. It is not repeated for every release. Colors were confirmed by eye on a Lightpad Block M with firmware 1.1.0 and a LUMI Keys with firmware 1.3.9 on September 7, 2026. Lighting on the original Lightpad Block is [still being checked](https://github.com/hyperb1iss/blocksd/issues/1).

**Partly** means some of it has been reported. The ROLI Piano M is a renamed LUMI Keys, and blocksd shows it as a LUMI Keys Block. An owner reported it staying awake on Windows. A fix for its lighting and settings is waiting on [their check](https://github.com/hyperb1iss/blocksd/issues/24).

**Untested** means nobody has reported either way. If you have one, please file a [hardware report](https://github.com/hyperb1iss/blocksd/issues/new/choose).

Playing a LUMI while blocksd lights it, steady timing over long sessions, and exact color matching have not been checked on any Block.

## LED Capabilities

The first frame loads the appropriate LittleFoot renderer. Pixel delivery waits for complete upload acknowledgement and a matching renderer challenge reply. Accepted API frames confirm daemon acceptance, not visible output (see [LittleFoot status](../architecture/littlefoot)).

| Device                | Discovery capability                                   | Frame API                     | CLI                                                       |
| --------------------- | ------------------------------------------------------ | ----------------------------- | --------------------------------------------------------- |
| Lightpad / Lightpad M | `grid_width = 15`, `grid_height = 15`, `key_count = 0` | Binary bitmap or JSON `frame` | `led solid`, `rainbow`, `gradient`, `checkerboard`, `off` |
| LUMI Keys             | `grid_width = 0`, `grid_height = 0`, `key_count = 24`  | JSON `key_frame`              | `led keys`                                                |

Key lighting requires LUMI firmware 1.3.0 or newer. Other recognized Blocks can participate in discovery and keepalive, but do not expose a supported lighting surface.

## Touch and Button Events

The decoder handles Blocks touch and button messages when a device emits them. Touch coordinates and pressure are normalized; velocity is signed. The API exposes touch position, pressure, velocity, contact index, and device timestamp, plus button press/release actions with the protocol button ID and its ROLI SDK function name. Ordinary MIDI notes and MPE events are not translated into touch events by this API.

## DNA Mesh Networking

Blocks devices with DNA magnetic connectors can form a mesh. When blocks are physically connected:

- The USB-connected block becomes the master (topology index 0)
- DNA-connected blocks get indices 1+
- All protocol messages to non-master blocks are routed through the master
- Touch events from DNA blocks arrive through the master's USB connection

blocksd tracks the full mesh topology and maintains keepalive for all devices in the chain.

## Device Memory

Devices have limited memory for LittleFoot programs:

| Device Type          | Program + Heap | Stack     |
| -------------------- | -------------- | --------- |
| Pad Block (Lightpad) | 7200 bytes     | 800 bytes |
| Control Block        | 3000 bytes     | 800 bytes |

The Lightpad renderer takes 474 bytes plus a 900-byte heap, which holds two complete frames. The LUMI renderer takes 144 bytes plus a 48-byte heap.

## USB Identification

ROLI's vendor ID is `0x2AF4`. The daemon scans MIDI port names for the words "BLOCK" or "Block", pairs matching inputs and outputs, and uses serial prefixes to identify device types. The current detector does not inspect USB IDs or sysfs.
