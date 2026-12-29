# corefw-app-example

Glow ist eine eigenständig kompilierbare Rust-App für CoreFW. Ein gedrücktes Pad leuchtet türkis. Das Framework, das Linkerskript und alle Geräteprofile liegen hier im Repository. Für die App brauchst du keinen Firmware-Checkout.

## Inbetriebnahme

Installiere rustup und Python mit venv (getestet mit Python 3.12). Rustup liest beim ersten Build die gepinnte Toolchain und installiert das Thumb-Target. Für die Übertragung brauchst du CoreFW mit Custom-Apps-Unterstützung auf dem Launchpad und einen zugänglichen USB-MIDI-Port.

```sh
git clone git@github.com:anthonyhfm/corefw-app-example.git
cd corefw-app-example
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install -r requirements.txt
cargo build
python3 package.py
python3 send.py dist/glow.capp
```

Der Packager baut das Release-ELF mit Cargo.lock, prüft dessen Segmente und Relokationen und erzeugt eine Datei für alle kompatiblen Modelle. Die Matrix steht auch in `dist/compatibility.json`. Mit `python3 package.py --json` erhältst du dieselbe Ausgabe auf stdout.

- `python3 send.py dist/glow.capp --check --json` prüft Gerät, RAM und freien Speicher ohne Schreibzugriff.
- Bei mehreren Geräten wählst du mit `--device lppmk3|lpx|mini|lpp|mk2` ein Modell oder mit `--port "…"` den genauen Namen des MIDI-Ausgangs. Der DAW-Port ist für die Dateiverwaltung gesperrt.
- `INSTALLED` bestätigt Dateigröße und CRC nach dem atomaren Commit. `UNCHANGED` spart einen weiteren Flash-Schreibvorgang. Bei `BUSY` beende die aktive App über Setup. Eine abgebrochene Verbindung gibt die Schreibsperre nach spätestens zehn Sekunden Inaktivität frei.
- Öffne Setup (Pro-Modelle per Setup-Taste, sonst Taste 95 halten). Die installierten Apps folgen in Katalogreihenfolge direkt auf die eingebauten Modi. Die erste App liegt auf dem Pro MK3 auf **21**, auf dem X auf **22** und auf Mini MK3, Pro und MK2 auf **31**. Wähle ihr Pad und verlasse Setup, um sie zu starten. Bei Platzmangel blättern **35** und **38** durch die Custom Apps.

**Installiere ausschließlich vertrauenswürdige Apps.** Während keine Custom App läuft, kann ein angeschlossener MIDI-Host ohne weitere Bestätigung Apps und App-Daten schreiben und löschen. Beim Start läuft der Code mit den Rechten der Firmware. Ein Fehler oder eine Endlosschleife kann das Gerät bis zum Neustart blockieren.

## Eigene App

Passe `manifest.json` und `src/main.rs` an. Das optionale Feld `"color": "#00ff80"` auf oberster Ebene bestimmt die Farbe des Modus in Setup. Verwende sechs Hexziffern nach dem Rautezeichen. Schwarz (`#000000`) ist für leere Pads reserviert. Ohne Angabe ist die Farbe Türkis (`#00ffb0`). Der gewählte Modus leuchtet in der angegebenen Farbe, die anderen sind gedimmt.

Die ID bestimmt den Dateinamen und muss aus 1–32 Zeichen aus `a-z`, `0-9`, `_` oder `-` bestehen. Der Anzeigename darf UTF-8 enthalten. Unter `compatibility.requires` und `optional` stehen die Fähigkeiten `surface`, `led.rgb`, `midi` und `aftertouch`. Nur bei Bedarf schränkt z. B. `"devices": ["lpx", "lpp"]` innerhalb von `compatibility` die Modelle ein.

```rust
#![no_std]
#![no_main]

use corefw_app::{app, App, AppHost, SurfaceEvent};

struct Glow;
app!(Glow, Glow);

impl App for Glow {
    fn on_enter(&mut self, host: &mut AppHost<'_>) {
        host.driver().fill(0);
    }

    fn on_surface(&mut self, host: &mut AppHost<'_>, event: SurfaceEvent) {
        host.led().set(event.index, if event.pressed { 0x00ff80 } else { 0 });
    }
}
```

Alle sieben Methoden des [App-Traits](framework/src/lib.rs) sind optional. `app!(Typ, Initialwert)` erzeugt eine Instanz mit konstantem Initialwert. Die Firmware initialisiert sie bei jedem Start neu.

- `on_enter` und `on_exit` umschließen den Lebenszyklus. `host.exit()` fordert die Rückkehr zum Performance-Modus an.
- `on_surface` erhält den rotierten logischen Index, `on_surface_raw` anschließend den physischen. Nutze `host.led()` für logische Farben, Paletten, Flash und Pulse und `host.driver()` für die direkte Treiberausgabe.
- `on_aftertouch` erhält Index und Druckwert auf unterstützten Modellen. Prüfe optionale Funktionen mit `host.capabilities()`. Die Modellkennung liefert `host.driver().device_id()`.
- `on_midi` empfängt kurze MIDI-Ereignisse. `host.driver().send_midi(MidiPort::Midi, &[0x90, 60, 100])` reiht eine Nachricht ein. Ausgabe funktioniert auf Midi und Daw, bis 135 Byte einschließlich SysEx-Rahmen. Prüfe den booleschen Rückgabewert bei voller Queue.
- `on_tick` läuft im Firmware-Takt. Halte alle Callbacks kurz. Sie teilen Stack und Ausführungszeit mit CoreFW. Verwende keine blockierenden Warteschleifen und keine großen lokalen Arrays. Lege dauerhaften Zustand in der App-Struktur ab.

## Speicher und Portabilität

| Modell | Paket inklusive Metadaten | .data + .bss | Code und Konstanten |
| --- | ---: | ---: | --- |
| Pro MK3 | 32 KiB | 16 KiB | einmalig in SRAM |
| X, Mini MK3 | 8 KiB | 8 KiB | einmalig in SRAM |
| Pro, MK2 | 8 KiB | bis 4 KiB | direkt im internen Flash |

Der Live-Wert von INFO hat Vorrang. Zusätzlich braucht die aktive App 512 Byte für offene MIDI-Noten, ggf. Ausrichtung und Platz auf dem gemeinsamen Stack. Eine App ohne Zustand kann null Byte Daten-RAM belegen. Auf Pro und MK2 benötigt sie zusammenhängende 2-KiB-Blöcke. Der Marker `ROOT` am Anfang eines solchen Blocks ist reserviert. Updates brauchen bis zum Commit Platz für beide Versionen und einen Arbeitsblock. Bei `NO_SPACE` oder `FRAGMENTED` bleibt die bisherige Version erhalten.

Das Ziel ist `thumbv7m-none-eabi` mit ROPI/RWPI. Lass die Cargo-Flags und das Linkerskript unverändert. Konstante Farbtabellen und Funktionszeiger im initialisierten, veränderlichen Zustand sind möglich. Absolute Zeiger in schreibgeschützten Tabellen, Ausrichtungen über acht Byte und inkompatible Bibliotheksrelokationen lehnt der Packager ab. Auch formatierte Strings oder Trait-Objekte können solche Tabellen erzeugen. Das Framework benötigt weder Heap noch eigenen Executor.

## Dateiverwaltung und Tests

`corefw.py` bietet dieselben Operationen für ein grafisches Frontend. Die Schnittstelle gilt für den USB-Host. In der App selbst ist Dateizugriff für eine spätere ABI vorgesehen.

```python
from corefw import connect
from capp import parse

with connect() as device:
    print(device.info(), device.usage())
    for item in device.list("/apps"):
        print(parse(device.read("/apps/" + item["name"])))
```

Die Firmware legt `/apps` beim ersten erfolgreichen Upload an. App-Daten können unter `/data/<id>/` liegen und bleiben beim Entfernen einer App erhalten. Zum Sichern und Verwalten dienen `stat`, `read`, `preflight`, `mkdir`, `write` und `remove`. Firmware-Einstellungen, Paletten und Components bleiben über diese Schnittstelle schreibgeschützt.

`python3 -m unittest discover -s tests` prüft Paketformat und Transport ohne Launchpad. `python3 package.py --probe` erzeugt die separate ABI-Test-App mit initialisierten Daten, BSS und einem Funktionszeiger. Danach erzeugt `python3 package.py` wieder die Glow-Matrix.
