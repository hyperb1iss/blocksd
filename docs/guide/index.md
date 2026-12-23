# Introduction

ROLI Blocks are pressure-sensitive pads, keyboards, and controllers that snap together magnetically. They only work fully while a computer keeps talking to them. Without that, a Block shows a searching animation and eventually powers off.

ROLI's own apps did the talking. They never ran on Linux, and ROLI entered administration in October 2026, so they are no longer a dependable option on macOS and Windows either.

**blocksd** does the job instead. It is a small background program, a daemon, that implements ROLI's host protocol from the published SDK source. It needs none of ROLI's software.

## What It Does

| You want to                           | blocksd                                                                    |
| ------------------------------------- | -------------------------------------------------------------------------- |
| Plug in and play                      | Finds each Block, starts it, and keeps it awake, including joined Blocks   |
| Change settings and keep them         | [Dashboard](./web-dashboard) and [commands](/reference/cli), saved presets |
| Light up a Lightpad or LUMI Keys      | [LED commands](/reference/cli#blocksd-led) and a streaming API             |
| Use touches in your own program       | [Event stream](/reference/api#event-stream) with position and pressure     |
| Run a LittleFoot program on the Block | [Compile and load](./programs) from source                                 |

Your DAW or synthesizer still makes the sound. On Linux and macOS, it can use the same Blocks while blocksd runs.

## How It Works

ROLI's protocol runs inside ordinary MIDI SysEx messages. The daemon repeats one loop for each USB connection:

1. Find a MIDI port that belongs to a Block.
2. Ask for its serial number and for every Block joined to it.
3. Switch each Block into API mode, the state in which it accepts commands.
4. Ping each Block often enough to keep it there.
5. Pass touches, settings, and light between your Blocks and your programs.

The [connection lifecycle](/protocol/lifecycle) page has the exact messages and timing.

## What Has Been Tested

blocksd is alpha software. These combinations have been checked on real hardware:

| Block            | Firmware | Checked                                         |
| ---------------- | -------- | ----------------------------------------------- |
| Lightpad Block M | 1.1.0    | Stays awake, lighting, touch                    |
| LUMI Keys Block  | 1.3.9    | Stays awake, key lighting, reading its settings |

Playing a LUMI while blocksd lights it, long lighting sessions, and exact color matching still need hardware checks. See [supported devices](/reference/devices) for every Block and what is known about it.

## Next Steps

- [Install blocksd](./installation)
- [Connect your first Block](./quick-start)
- [Tour the dashboard](./web-dashboard)
