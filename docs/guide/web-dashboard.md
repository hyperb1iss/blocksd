# Controller Dashboard

The dashboard configures your ROLI hardware and saves setups for the next session. Your DAW or synthesizer handles sound generation.

## Open the dashboard

Start the service or run `blocksd run`, then open the existing dashboard:

```bash
blocksd ui
blocksd ui --no-browser          # print the daemon's dashboard URL
```

The default address is `http://localhost:9010`. The `ui` command connects to the running daemon; it does not start another MIDI session. Set `web_host` and `web_port` in the daemon configuration to change the address.

## Devices

![The dashboard with a Lightpad Block M joined to the left of a LUMI Keys Block](/dashboard.png)

The stage at the top draws your connected Blocks to scale and joins them at the DNA ports they report, so it matches the layout on your desk. Blocks on separate USB connections stand apart. Select a Block there or in the sidebar to open its settings, presets, and program.

While blocksd is lighting a Block, the drawing shows the colors on it: the last frame a Lightpad confirmed drawing, or the last colors sent to a LUMI. It cannot show light that comes from the Block's own program, so otherwise a moving wave marks the selected Block. Touches and button presses appear when the device sends them. The drawing is not a musical MIDI monitor.

Settings come from the daemon's shared metadata and device-reported ranges. MIDI modes use selectors, boolean settings use switches, and numeric settings use a slider with an exact value beside it. A slider sends its value once, when you let go of the pointer or the arrow key. A typed value sends on Enter or when you leave the field, and Escape cancels it. A number outside the device's range is not sent; the range appears under the field. An unavailable range leaves a setting read-only. The dashboard does not guess which settings a device program supports.

Opening a Block or pressing **refresh** requests the hardware's active factory settings. Controls populate as the device reports them. If the list stops partway, the page says so and **refresh** reads it again.

A Block marked **not answering** is attached but does not reply to the daemon, so nothing sent to it will work. Its settings return when it answers. If it stays that way, turn the Block off and on.

After changing a setting, wait for device confirmation. A successful send remains pending until the device reports the requested value. A rejected value or missing readback is shown as an error, and the control returns to the last value the device reported. Saving a preset captures reported values rather than an unconfirmed edit.

The daemon status at the bottom of the sidebar opens the version and address.

## Presets

Save a named snapshot from a device's **presets** tab. Saving waits until the device has reported its whole list, so a preset never misses settings that were still arriving. Only writable settings with valid reported values are saved; the dashboard reports any excluded settings. The presets page lists saved setups, including those belonging to disconnected devices.

- **Apply** sends a snapshot to its original device and waits for setting readback.
- **Apply on connect** selects the preset for the next USB connection or daemon start. Enabling it does not immediately change settings. Only one preset per device can be selected.
- **Export** downloads a JSON file; **import** validates that file and creates a separate preset. Imported presets have automatic restoration disabled.
- **Delete** removes the saved snapshot without changing the device's current settings.

Presets belong to the exact device serial and family. Application validates every setting against current reported ranges before sending the first write. If a MIDI send fails partway through, some settings may already have changed; refresh and inspect the device before retrying.

Automatic restoration waits for all saved settings to have reported ranges. The daemon attempts restoration once per USB connection and logs send failures. Brief topology dropouts within that connection preserve unsaved edits; detaching a DNA-connected block alone does not re-arm restoration. Confirm resulting values in the device settings; saved presets do not establish physical device compatibility.

## Storage and upgrades

On Linux, presets live in `$XDG_CONFIG_HOME/blocksd/presets.json`, defaulting to `~/.config/blocksd/presets.json`. Under systemd, blocksd uses the managed `CONFIGURATION_DIRECTORY`. On macOS, presets live in `~/Library/Application Support/blocksd/presets.json`.

Re-run `blocksd install --no-udev` after upgrading an existing Linux service to install its writable configuration directory. The installer restarts the service. Export important presets before changing installations. If the preset file cannot be read, the daemon keeps devices connected but disables preset operations and logs the file error; the original file is left untouched.

The HTTP server serves the bundled React app; WebSocket carries device events and requests. Browser WebSocket connections must use the dashboard's own origin. Native API clients may omit Origin; this is not network authentication. See the [API reference](../reference/api) for the protocol.
