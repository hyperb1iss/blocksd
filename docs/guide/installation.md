# Installation

Pick the row that matches your system. blocksd runs as a background service on Linux and macOS, and in a terminal window on Windows.

| Platform         | Install                                                                 | Start the service                       |
| ---------------- | ----------------------------------------------------------------------- | --------------------------------------- |
| Arch Linux       | `yay -S blocksd`                                                        | `systemctl --user enable --now blocksd` |
| macOS, Homebrew  | `brew install hyperb1iss/tap/blocksd`                                   | `blocksd install`                       |
| Any Linux, macOS | `uv tool install --python 3.13 blocksd`                                 | `blocksd install`                       |
| Windows          | `uv tool install --python 3.13 blocksd`, after [the compiler](#windows) | `blocksd run` in a terminal             |

On Linux, reconnect your Blocks after the first install so the new device permissions apply. Then [check that it works](#verify).

## Verify

```bash
blocksd status
```

With a Block connected, you should see its name, serial number, battery, and firmware. `blocksd ui` opens the dashboard.

If the command cannot reach the daemon, read its log:

```bash
journalctl --user -u blocksd --no-pager -n 30              # Linux
tail -n 30 ~/Library/Logs/blocksd/stderr.log               # macOS
```

Then see [Troubleshooting](../troubleshooting).

## Installer Script

If you do not have uv, the installer script brings its own copy, installs blocksd, and starts the service. It supports Linux and macOS. Download it, read it, and run it as your normal user:

```bash
curl -fsSL https://github.com/hyperb1iss/blocksd/releases/latest/download/install.sh -o install-blocksd.sh
less install-blocksd.sh
bash install-blocksd.sh
```

The installer installs or upgrades the latest PyPI release in an isolated uv tool environment. On Linux it installs udev rules (using sudo) and enables and restarts the systemd user service. On macOS it installs and starts a per-user LaunchAgent without sudo. Re-running the same command upgrades an existing installation.

To select a release or skip parts of setup:

```bash
bash install-blocksd.sh --version 0.8.0
bash install-blocksd.sh --no-udev
bash install-blocksd.sh --no-service
bash install-blocksd.sh --no-enable
```

The `--no-enable` option writes and reloads the service file without enabling, starting, or restarting the service. Existing systemd drop-ins are preserved. Run `bash install-blocksd.sh --help` for the complete options.

## Upgrade

Upgrade with whatever installed blocksd, then restart the service so it runs the new version:

| Installed with   | Upgrade                                      |
| ---------------- | -------------------------------------------- |
| AUR              | `yay -S blocksd`                             |
| Homebrew         | `brew upgrade blocksd && blocksd install`    |
| uv               | `uv tool upgrade blocksd && blocksd install` |
| Installer script | Run the script again                         |

On Arch, restart it with `systemctl --user restart blocksd`. If the shell cannot find `blocksd` after a uv install, run `uv tool update-shell` and open a new terminal.

## Linux

The udev file at `/etc/udev/rules.d/99-roli-blocks.rules` grants all local users read/write access to matching ROLI devices (`MODE="0666"`) and adds the `uaccess` tag. Installation requires sudo. Reconnect your devices after installing the rules.

The user service at `~/.config/systemd/user/blocksd.service` starts on login and uses systemd readiness and watchdog notifications. Its sandbox includes `ProtectSystem=strict`, `NoNewPrivileges`, and `PrivateTmp`.

```bash
blocksd install                  # udev + service + enable and restart
blocksd install --no-udev        # skip udev rules
blocksd install --no-enable      # write/reload service without restarting
blocksd install --no-service     # skip the service
```

### Building python-rtmidi

ALSA runtime support is required. If python-rtmidi needs to compile from source, install a C/C++ toolchain, pkg-config, and ALSA/JACK development headers. For Debian or Ubuntu:

```bash
sudo apt-get install build-essential pkg-config libasound2-dev libjack-jackd2-dev
```

Use the equivalent development packages for your distribution. The installer does not install distribution packages.

## macOS

`blocksd install` creates a LaunchAgent at `~/Library/LaunchAgents/tech.hyperbliss.blocksd.plist` for your user. It starts at login, restarts after a crash, and needs no sudo or device permission rules. Run the command from a normal desktop login.

| What          | Where                                                       |
| ------------- | ----------------------------------------------------------- |
| Logs          | `~/Library/Logs/blocksd/`                                   |
| Configuration | `~/Library/Application Support/blocksd/config.toml`         |
| Unix socket   | `/tmp/blocksd-<uid>/blocksd.sock`, with `id -u` for `<uid>` |

The agent points at the exact program that installed it. Homebrew does not start anything by itself, and an upgrade can move the program, so run `blocksd install` again after each upgrade. Run `blocksd uninstall` before `brew uninstall blocksd`.

`blocksd install --no-enable` writes the agent without starting it, and `--no-service` skips it.

LUMI Keys over USB and a Lightpad Block M joined to it have been confirmed starting on macOS. Sleep and wake, and playing through a DAW at the same time, have not been checked on hardware yet. Close ROLI Dashboard while blocksd runs, because two hosts will fight over the same Block.

If python-rtmidi builds from source, install Xcode Command Line Tools with `xcode-select --install`.

## Windows

Windows support is a preview. The daemon runs in a terminal window, and lighting has not been confirmed on Windows hardware.

One dependency, python-rtmidi, has no ready-made Windows build for Python 3.13 or newer, so it compiles during installation. Install [Microsoft C++ Build Tools](https://visualstudio.microsoft.com/visual-cpp-build-tools/) with the "Desktop development with C++" workload first. Then open Developer PowerShell:

```powershell
uv tool install --python 3.13 blocksd
blocksd run
```

Leave that terminal running. In a second terminal:

```powershell
blocksd status
blocksd ui
```

Press Ctrl+C in the first terminal to stop. Windows commands use the dashboard's local WebSocket endpoint at `127.0.0.1:9010`; they do not open another MIDI connection. The Unix socket API is disabled by default on Windows. The `--socket` option and `api_socket` setting are not supported there. Keep `web_enabled = true` for device commands.

Configuration and presets live in `%APPDATA%\blocksd`. To change the web port, set `web_port` in `%APPDATA%\blocksd\config.toml` so both the daemon and commands use the same endpoint. An existing configuration copied from Linux or macOS must set `api_enabled = false` and remove `api_socket`.

Discovery recognizes LUMI and ROLI Piano M names and pairs WinMM's independently numbered input/output ports. Close ROLI Dashboard and other applications that own those MIDI ports before starting blocksd. Background service installation is not implemented on Windows; `blocksd install` remains a Linux/macOS command.

Windows startup, transport, and discovery have automated checks. Physical Piano M renderer execution, unplug/replug, and DAW coexistence still need device testing. An acknowledged program upload does not establish that the renderer is running or that its LEDs changed.

## From Source

Install the development tools listed in [CONTRIBUTING.md](https://github.com/hyperb1iss/blocksd/blob/main/CONTRIBUTING.md), then build the dashboard before installing the service:

```bash
git clone https://github.com/hyperb1iss/blocksd.git
cd blocksd
just install
just web-build
uv run --locked blocksd install
```

Keep the checkout and its virtual environment at that path while the service uses it. After updating the checkout, sync dependencies, rebuild the dashboard, and rerun `uv run --locked blocksd install` to restart the service.

## Uninstall

```bash
blocksd uninstall               # native service (plus udev rules on Linux)
uv tool uninstall blocksd       # Python package (uv installations)
```

User configuration is retained. For a distribution package, remove the package through its package manager.

## Next Steps

- [Quick start](./quick-start): connect your first Block
- [Web dashboard](./web-dashboard): change settings and save presets
