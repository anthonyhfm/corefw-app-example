#![no_std]
#![no_main]

use corefw_app::{App, AppHost, SurfaceEvent, app};

struct Glow;
app!(Glow, Glow);

impl App for Glow {
    fn on_enter(&mut self, host: &mut AppHost<'_>) {
        host.driver().fill(0);
    }

    fn on_surface(&mut self, host: &mut AppHost<'_>, event: SurfaceEvent) {
        let color = if event.pressed { 0x00ff80 } else { 0 };
        host.led().set(event.index, color);
    }
}
