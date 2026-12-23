# Quick Start

This assumes blocksd is [installed](./installation) and its service is running. On Windows, or from a source checkout, run `blocksd run` in a second terminal and leave it open.

## Connect a Block

Plug a Block in over USB. Snap any others onto it. Then ask the daemon what it found:

```bash
blocksd status
```

You should see every Block with its serial number, battery, and firmware. If the list is empty, see [Device not detected](../troubleshooting#device-not-detected).

## Open the Dashboard

```bash
blocksd ui
```

Your Blocks appear laid out the way they are on your desk. Select one to change its settings, save a preset, or load a program. The [dashboard guide](./web-dashboard) covers each part.

## Light It Up

On a Lightpad:

```bash
blocksd led rainbow
blocksd led solid '#e135ff'
blocksd led gradient e135ff 80ffea --vertical
blocksd led off
```

On LUMI Keys, with firmware 1.3.0 or newer:

```bash
blocksd led keys                 # rainbow
blocksd led keys '#e135ff'       # one color
blocksd led keys 000000          # off
```

The first command takes a moment longer, because the daemon loads a small drawing program onto the Block. That program stays until you restore the Block's own:

```bash
blocksd program reset
```

## Change a Setting

```bash
blocksd config list              # numbers and names
blocksd config get 10            # read velocity sensitivity
blocksd config set 10 50         # change it
```

`config set` finishes when the Block reports the new value back. If it does not, the command fails and says so.

::: tip More than one Block?
Add `--device SERIAL` to choose one, using a serial number from `blocksd status`.
:::

## Watch What It Is Doing

Stop the service and run the daemon in your terminal to see every step:

```bash
systemctl --user stop blocksd    # Linux
blocksd run -v
```

Press Ctrl+C to stop, then start the service again with `systemctl --user start blocksd`.

## What's Next

- [Configuration](./configuration): the daemon's own settings file
- [LittleFoot programs](./programs): run your own code on a Block
- [CLI reference](/reference/cli): every command
- [External API](/reference/api): use Blocks from your own program
