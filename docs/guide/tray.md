# System Tray

An optional Linux tray icon that shows whether blocksd is running and which devices are connected. It talks to the running daemon and never opens a MIDI port, so closing it leaves your devices connected.

![The tray menu on GNOME with a LUMI Keys Block and a Lightpad Block M connected](/tray.png)

## Install

The tray is an extra. A plain `blocksd` install does not include it.

```bash
uv tool install --python 3.13 'blocksd[tray]'
blocksd tray
```

With pip, use `pip install 'blocksd[tray]'`. The extra adds one small package, `dbus-fast`.

If you installed blocksd from the AUR, install `python-dbus-fast` with pacman instead.

## Desktop support

| Desktop                           | Setup                                                                                                  |
| --------------------------------- | ------------------------------------------------------------------------------------------------------ |
| KDE Plasma, and most other panels | None. The panel needs StatusNotifierItem support.                                                      |
| GNOME                             | Enable the [AppIndicator extension](https://extensions.gnome.org/extension/615/appindicator-support/). |
| Bars with only the older X11 tray | Not supported. This includes i3bar and Polybar.                                                        |
| macOS and Windows                 | Not supported yet. Use `blocksd status` and `blocksd ui`.                                              |

The tray has been checked on GNOME 51. KDE Plasma and other panels read the same interface but have not been tried yet. If no tray is running, `blocksd tray` waits and adds the icon when one appears.

## The menu

- The first line and the icon show whether the daemon is online. The icon is dimmed while it is offline.
- Each connected device has a row, which appears and disappears as devices come and go. Clicking it opens the dashboard.
- The battery level is the last one the daemon read. The daemon stops asking about 90 seconds after a device connects, so the number can be old.
- **not answering** means the device is attached but has stopped replying to the daemon. It can also show for a moment while a device connects.
- **open dashboard** opens the address the daemon reports. It is hidden when `web_enabled` is off.
- **start**, **stop** and **restart service** control the service that `blocksd install` set up. If the service is running while the daemon shows as offline, restart it.
- **quit tray** closes the icon and leaves the daemon running.

If you started the daemon yourself with `blocksd run`, the menu shows its devices without service controls. Stop it from the terminal it runs in.

When an action fails, the menu says so. The service log has the reason:

```bash
journalctl --user -u blocksd -n 30
```

The tray reads the daemon's Unix socket, so `api_enabled` must stay on. It uses the same `api_socket` setting and `--socket` option as the other commands.

## Start on login

```bash
mkdir -p ~/.config/autostart
cat > ~/.config/autostart/blocksd-tray.desktop <<DESKTOP
[Desktop Entry]
Type=Application
Name=blocksd tray
Exec=$(command -v blocksd) tray
DESKTOP
```

Delete that file to stop it. Starting the tray twice is harmless; the second one exits.
