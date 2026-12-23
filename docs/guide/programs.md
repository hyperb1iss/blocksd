# LittleFoot programs

Load a `.littlefoot` source file onto a connected Block through the running daemon. Loading replaces the active device program temporarily. blocksd does not save it as the startup default.

## Load from the dashboard

Open `blocksd ui`, select a device, and open its **program** tab. Choose a `.littlefoot` file, then press **load program**. Selecting a file alone does not send it to the device.

If the program imports files outside the bundled LittleFoot library, add them under **include files** before loading. Each filename must be unique, including the main source filename. The selected files must total no more than 256 KiB.

Compiler errors appear under the form. Error line numbers refer to the compiled source after includes are expanded and metadata defaults are added, so they may differ from the selected file's line numbers. After compilation, the status follows the upload. **uploaded** means the device acknowledged the transfer; it does not establish that the application is running correctly. Test the program's controls and musical output on your hardware.

## Load from the command line

Start the service or `blocksd run`, then find the device serial:

```bash
blocksd status
blocksd program load Seqoli.littlefoot --device SERIAL
blocksd program status --device SERIAL
```

Replace `SERIAL` with the serial reported by `blocksd status`. The device option can be omitted when exactly one device is connected. These commands use the daemon's MIDI connection.

The CLI collects referenced local includes from the selected file's directory and its subdirectories. It preserves their relative paths, so `#include "helpers/Patterns.littlefoot"` works when that file is inside the source directory. References outside that directory are not read automatically.

Supply additional files explicitly when needed:

```bash
blocksd program load MyProgram.littlefoot --device SERIAL \
  --include Helpers.littlefoot --include Patterns.littlefoot
```

Explicit `--include` files are supplied by basename: a source line such as `#include "Helpers.littlefoot"` resolves to the file supplied with that name. Conflicting duplicate include names are rejected. The daemon receives the selected source bundle and does not search your filesystem for missing includes.

The bundled library provides `AppleControlSurface.littlefoot`, `ClusterSync.littlefoot`, `ConfigIds.littlefoot`, `NoteGridBase.littlefoot`, `RPNHandler.littlefoot`, and `Scale.littlefoot`. These files do not need a separate upload.

Programs written for ROLI Dashboard can declare variables in metadata. blocksd supports declared defaults for `int`, `float`, `bool`, and `midiNote` variables. Other metadata types, including `colour` and `option`, are rejected with a compiler error. Support for these four types does not establish compatibility with every Dashboard program.

The supported variables become fixed defaults in the compiled program. They do not become editable dashboard settings; changing a declared default requires loading the modified source again.

The compiled program and its declared heap must fit the selected device's memory. Source size alone does not predict whether a program fits.

## Restore the saved program

Press **restore saved program** on the **program** tab, or run:

```bash
blocksd program reset --device SERIAL
```

The reset requests the program saved on the device and releases blocksd's temporary program ownership. It is not a factory reset. blocksd does not keep a copy of whichever temporary program was running before the load.

Lighting requests cannot silently replace a custom program loaded by blocksd. Restore the saved program before using `blocksd led` again.

## Diagnose lighting startup

The **program** tab also reports the state of blocksd's lighting renderer, with its size in bytes and the daemon's latest message.

| State                 | Meaning                                                                                  |
| --------------------- | ---------------------------------------------------------------------------------------- |
| uploading             | the device has not acknowledged the complete upload yet                                  |
| waiting for the block | the upload was acknowledged; the renderer has not replied to its execution challenge     |
| running               | the renderer answered the current challenge; visible output still needs a hardware check |
| not answering         | the upload or the renderer's reply did not arrive in time; the message says which        |

Custom programs do not implement blocksd's renderer challenge, so their successful upload is reported separately. If a lighting renderer does not answer, record the device model, firmware, program status, and verbose daemon log before changing the program. An upload acknowledgement alone is not a reason to bypass the challenge.
