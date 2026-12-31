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

Only install trusted apps; they run with firmware privileges.
