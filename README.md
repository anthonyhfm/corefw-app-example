# CoreFW App Example

A minimal Rust app for CoreFW. Glow lights up pads while they are pressed.

## Build and install

Requires Rust, Python 3 and a Launchpad running CoreFW with Custom Apps support.

```sh
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt
python3 package.py
python3 send.py dist/glow.capp
```

Select Glow in Setup to launch it. Edit `src/main.rs` and `manifest.json` to create your own app.

Only install trusted apps. They run with firmware privileges.

## Capabilities

In [manifest.json](manifest.json), list features your app needs under `compatibility.requires`. The installer reports `MISSING_CAPABILITY` if the device lacks one. Use `optional` for features the app can work without. Glow uses this configuration.

```json
{
  "abi": 1,
  "requires": ["surface", "led.rgb"],
  "optional": ["aftertouch", "sysex"]
}
```

| Manifest key | Bit | Rust check on `host.capabilities()` | What it provides |
| --- | --- | --- | --- |
| `surface` | `0x01` | `.surface()` | Pad presses and releases via `on_surface` and `on_surface_raw` |
| `led.rgb` | `0x02` | `.rgb()` | RGB output via `host.led().set()` |
| `aftertouch` | `0x04` | `.aftertouch()` | Pressure changes via `on_aftertouch` on Launchpad X and the original Pro |
| `midi` | `0x08` | `.midi()` | Short MIDI input via `on_midi` and MIDI output including SysEx via `send_midi` |
| `sysex` | `0x10` | `.sysex()` | Addressed SysEx input via `on_sysex` |

Current CoreFW supports all five capabilities on X and the original Pro (`caps = 31`). Mini MK3, MK2 and Pro MK3 support all except app aftertouch (`caps = 27`). Check the connected firmware with `python3 send.py dist/glow.capp --check --json` and look for `device.caps`. The package report uses the bundled [device profiles](framework/profiles/devices.json).

The Rust checks tell you what the firmware supports. To receive SysEx, **also declare `sysex` in the manifest**, implement the callback and rebuild the package. Glow keeps it optional so the pads still work on older firmware. Move `sysex` to `requires` if your app depends on it. ABI v1 stays unchanged. Apps without the declaration never receive the new event.

## Send SysEx to a running app

Install and launch Glow, then run this from the project directory. Pad 44 should light up turquoise for one second.

```python
from time import sleep
from corefw import connect

with connect() as device:
    device.send_app("glow", [44, 1])
    sleep(1)
    device.send_app("glow", [44, 0])
```

Use the **USB MIDI port**. DAW and DIN do not deliver app SysEx. The full ID must match the running app's `manifest.json` ID. A message never launches an app or waits for a future mode switch.

In [src/main.rs](src/main.rs), `on_sysex(&mut self, host: &mut AppHost<'_>, payload: &[u8]) -> bool` receives only the payload. The buffer is valid only during the callback. Copy any bytes you need to keep. Return `true` to acknowledge acceptance. The default handler returns `false`.

Each app defines its own payload. Glow accepts two bytes, the logical pad index and either `1` for on or `0` for off. In the current orientation, the 8×8 grid starts at 11 in the bottom left. Moving right adds 1 and moving up adds 10.

### Wire format

All bytes below are hexadecimal. The second pair switches on pad 44 (`2C`) and shows a successful reply.

```text
F0 00 20 29 02 7F 06 01 <seq> <n> <id...> <payload...> F7
F0 00 20 29 02 7F 07 01 <seq> <status> F7

F0 00 20 29 02 7F 06 01 01 04 67 6C 6F 77 2C 01 F7
F0 00 20 29 02 7F 07 01 01 00 F7
```

- The CoreFW header is followed by `06` for requests or `07` for replies, then protocol version `01`. Each frame ends in `F7`.
- Choose a sequence number `seq` from `00` to `7F`. Wait for the reply with the same number before sending another request.
- `n` counts the 1–32 ASCII bytes in the ID (`a-z`, `0-9`, `_`, `-`). Omit the file extension and any terminator. For `glow` this gives `04 67 6C 6F 77`.
- Payload bytes range from `00` to `7F`. The complete request can contain up to 600 bytes, leaving 589 minus the ID length for the payload. Outgoing app messages via `send_midi` have a separate 135-byte limit.

| Status | Meaning |
| --- | --- |
| `00` | The app accepted the payload. |
| `01` | No active receiver matches the ID. |
| `02` | The app rejected the payload. |

`send_app()` raises `RuntimeError` for statuses `01` and `02`. Malformed frames or older firmware may produce no reply. A `TimeoutError` leaves acceptance unknown, so the client never retries automatically.
