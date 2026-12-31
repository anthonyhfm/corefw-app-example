#![no_std]
#![no_main]
use corefw_app::{AftertouchEvent, App, AppHost, MidiEvent, MidiPort, SurfaceEvent, app};

struct Probe {
    ticked: bool,
    count: u32,
    zero: *mut u32,
    f: fn(u32) -> u32,
}
#[inline(never)]
fn bump(n: u32) -> u32 {
    n + 1
}
static mut ZERO: u32 = 0;
static COLORS: [u32; 4] = [0x00ff80, 0xff0000, 0xff00ff, 0x0000ff];
app!(
    Probe,
    Probe {
        ticked: false,
        count: 40,
        zero: &raw mut ZERO,
        f: bump
    }
);
impl App for Probe {
    fn on_enter(&mut self, h: &mut AppHost<'_>) {
        self.count = (unsafe { core::ptr::read_volatile(&self.f) })(self.count);
        unsafe {
            let p = core::ptr::read_volatile(&self.zero);
            *p += 1;
            h.driver()
                .send_midi(MidiPort::Midi, &[0xb0, self.count as u8, ZERO as u8]);
        }
    }
    fn on_tick(&mut self, h: &mut AppHost<'_>) {
        if !self.ticked {
            self.ticked = h.driver().send_midi(MidiPort::Midi, &[0x90, 60, 99]);
        }
    }
    fn on_surface_raw(&mut self, h: &mut AppHost<'_>, e: SurfaceEvent) {
        if e.pressed {
            h.driver().send_midi(MidiPort::Midi, &[0xb0, 43, e.index]);
        }
    }
    fn on_aftertouch(&mut self, h: &mut AppHost<'_>, e: AftertouchEvent) {
        if e.value != 0 && h.capabilities().aftertouch() {
            h.driver().send_midi(MidiPort::Midi, &[0xb0, 45, e.index]);
        }
    }
    fn on_midi(&mut self, h: &mut AppHost<'_>, e: MidiEvent) {
        h.driver().send_midi(e.port, &[e.status, e.data1, e.data2]);
    }
    fn on_sysex(&mut self, h: &mut AppHost<'_>, payload: &[u8]) -> bool {
        if payload.is_empty() {
            h.exit();
        }
        h.capabilities().sysex()
            && payload
                .iter()
                .enumerate()
                .all(|(i, &v)| v == (i & 127) as u8)
    }
    fn on_surface(&mut self, h: &mut AppHost<'_>, e: SurfaceEvent) {
        h.led().set(e.index, COLORS[(e.index & 3) as usize]);
        if e.pressed && e.index == 44 {
            h.exit();
        }
    }
    fn on_exit(&mut self, h: &mut AppHost<'_>) {
        h.driver().send_midi(MidiPort::Midi, &[0xb0, 42, 1]);
    }
}
