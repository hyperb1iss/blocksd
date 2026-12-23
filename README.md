<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="https://raw.githubusercontent.com/hyperb1iss/blocksd/main/docs/public/brand/logo-dark.svg">
    <img src="https://raw.githubusercontent.com/hyperb1iss/blocksd/main/docs/public/brand/logo-light.svg" alt="blocksd" width="440">
  </picture>
</p>

<p align="center">
  <strong>Keeps ROLI Blocks alive on Linux, macOS, and Windows</strong>
</p>

<p align="center">
  <a href="https://github.com/hyperb1iss/blocksd/actions/workflows/ci.yml"><img src="https://github.com/hyperb1iss/blocksd/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
  <a href="https://pypi.org/project/blocksd/"><img src="https://img.shields.io/pypi/v/blocksd?color=e135ff" alt="PyPI"></a>
  <a href="https://aur.archlinux.org/packages/blocksd"><img src="https://img.shields.io/aur/version/blocksd?color=80ffea" alt="AUR"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-ISC-e135ff" alt="ISC license"></a>
</p>

<p align="center">
  <a href="#-install">Install</a> •
  <a href="#-use-it">Use it</a> •
  <a href="#-supported-blocks">Supported Blocks</a> •
  <a href="#-build-on-it">Build on it</a> •
  <a href="https://hyperb1iss.github.io/blocksd/">Documentation</a>
</p>

![The blocksd dashboard with a Lightpad joined to a LUMI Keys Block](https://raw.githubusercontent.com/hyperb1iss/blocksd/main/docs/public/dashboard.png)

ROLI Blocks only work fully while a computer keeps talking to them. Without that, a Block shows a searching animation and eventually powers off. ROLI's own apps did the talking, but they never ran on Linux, and the company entered administration in October 2026.

**blocksd** is an open source daemon that does the job instead. It finds your Blocks, keeps them awake, lights them, reads touches, and changes their settings. It needs none of ROLI's software.

## ⚡ What you get

- **Blocks that stay awake.** The daemon starts at login on Linux and macOS and keeps every Block inside its 5 second timeout, including ones joined magnetically to another.
- **A dashboard for your rig.** See your Blocks laid out the way they are on your desk, change their settings, and save presets that come back when you plug in.
- **A tray icon, if you want one.** On Linux, `blocksd[tray]` adds [a small menu](https://hyperb1iss.github.io/blocksd/guide/tray) with your Blocks, their battery, and the service controls.
- **Light.** Paint the Lightpad's 15×15 grid or all 24 LUMI keys from the command line or your own code.
- **Touch and buttons.** Position, pressure, velocity, and button presses, streamed to any program that asks.
- **LittleFoot programs.** Compile and load `.littlefoot` source onto a Block without ROLI Dashboard.
- **Room for your DAW.** ALSA and CoreMIDI let other software use the same Blocks while blocksd runs.

## 📦 Install

| Platform          | Command                                                                                                                                               |
| ----------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- |
| Arch Linux        | `yay -S blocksd`, then `systemctl --user enable --now blocksd`                                                                                        |
| macOS, Homebrew   | `brew install hyperb1iss/tap/blocksd`, then `blocksd install`                                                                                         |
| Any Linux, macOS  | `uv tool install --python 3.13 blocksd`, then `blocksd install`                                                                                       |
| Windows (preview) | `uv tool install --python 3.13 blocksd`, then `blocksd run` ([needs a C++ compiler](https://hyperb1iss.github.io/blocksd/guide/installation#windows)) |

`blocksd install` sets up the background service. On Linux it also installs udev rules, which needs sudo; reconnect your Blocks once they are in place. Windows has no background service yet, so leave `blocksd run` open in a terminal.

No uv yet? The installer script brings its own, then does both steps:

```bash
curl -fsSL https://github.com/hyperb1iss/blocksd/releases/latest/download/install.sh -o install-blocksd.sh
bash install-blocksd.sh
```

The [installation guide](https://hyperb1iss.github.io/blocksd/guide/installation) covers upgrades, building from source, and removal.

## 🎹 Use it

Plug in a Block, then check that the daemon sees it and open the dashboard:

```bash
blocksd status
blocksd ui
```

Light it up:

```bash
blocksd led rainbow                        # Lightpad
blocksd led gradient e135ff 80ffea
blocksd led keys '#e135ff'                 # LUMI Keys, firmware 1.3.0 or newer
```

Change a setting. The command waits until the Block reports the new value back:

```bash
blocksd config list                        # setting numbers and names
blocksd config set 10 50                   # velocity sensitivity
```

Every command talks to the running daemon. With more than one Block connected, add `--device SERIAL` to choose one. The [CLI reference](https://hyperb1iss.github.io/blocksd/reference/cli) has the rest.

## 🧩 Supported Blocks

| Block                                | Stays awake | Lighting       | Checked on hardware                                                                            |
| ------------------------------------ | ----------- | -------------- | ---------------------------------------------------------------------------------------------- |
| Lightpad Block M                     | Yes         | 15×15 RGB grid | Yes, firmware 1.1.0                                                                            |
| Lightpad Block                       | Yes         | 15×15 RGB grid | Earlier reports; lighting [is open](https://github.com/hyperb1iss/blocksd/issues/1)            |
| LUMI Keys Block                      | Yes         | 24 key colors  | Yes, firmware 1.3.9                                                                            |
| ROLI Piano M                         | Yes         | 24 key colors  | Reported awake on Windows; lighting [is open](https://github.com/hyperb1iss/blocksd/issues/24) |
| Seaboard Block                       | Expected    | None           | Not yet                                                                                        |
| Live, Loop, Touch, Developer Control | Expected    | None           | Not yet                                                                                        |

Have one of the untested ones? A [hardware report](https://github.com/hyperb1iss/blocksd/issues/new/choose) is the most useful thing you can send.

blocksd is alpha software. Lighting on a LUMI replaces its running program, and keeping every musical setting intact while it does is [still being worked on](https://hyperb1iss.github.io/blocksd/reference/devices).

## 🔌 Build on it

The daemon speaks JSON over a WebSocket and a Unix socket, with a compact binary format for streaming light. This prints your Blocks, then every touch:

```python
import asyncio
import json

from websockets.asyncio.client import connect


async def main():
    async with connect("ws://localhost:9010/ws") as daemon:
        await daemon.send(json.dumps({"type": "discover"}))
        for block in json.loads(await daemon.recv())["devices"]:
            print(block["name"], f"{block['battery_level']}%")

        await daemon.send(json.dumps({"type": "subscribe", "events": ["touch"]}))
        async for message in daemon:
            print(json.loads(message))


asyncio.run(main())
```

[Hypercolor](https://github.com/hyperb1iss/hypercolor) uses the same API to run its lighting effects across Lightpads and LUMI Keys. The [API reference](https://hyperb1iss.github.io/blocksd/reference/api) documents every message.

## 🔬 How it works

```mermaid
sequenceDiagram
    participant B as Block
    participant D as blocksd
    participant A as dashboard, CLI, your app
    D->>B: who are you?
    B-->>D: serial number and joined Blocks
    D->>B: begin API mode
    loop every 400 ms
        D->>B: ping
        B-->>D: acknowledged
    end
    B-->>D: touches, buttons, settings
    D-->>A: events
    A->>D: colors, settings, programs
    D->>B: only the bytes that changed
```

ROLI's protocol runs inside ordinary MIDI SysEx messages. The [protocol reference](https://hyperb1iss.github.io/blocksd/protocol/) documents the wire format, and the [architecture guide](https://hyperb1iss.github.io/blocksd/architecture/) explains how the daemon is put together.

## 🧪 Contribute

```bash
git clone https://github.com/hyperb1iss/blocksd.git
cd blocksd
just install
just check
```

The tests need no hardware. [CONTRIBUTING.md](CONTRIBUTING.md) has the workflow, and [VISION.md](VISION.md) has where this could go next.

## ⚖️ License

[ISC](LICENSE). blocksd is an independent project and is not affiliated with ROLI.

---

<p align="center">
  <sub>
    If blocksd keeps your Blocks alive, give it a star or <a href="https://ko-fi.com/hyperb1iss">support the project</a>
    <br><br>
    ✦ Built with obsession by <a href="https://hyperbliss.tech"><strong>Hyperbliss Technologies</strong></a> ✦
  </sub>
</p>
