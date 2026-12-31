#![no_std]
//! CoreFW native applications. The host borrow is valid for one callback.
#[doc(hidden)]
pub mod abi;
use abi::HostV1;

#[derive(Clone, Copy)]
pub struct SurfaceEvent {
    pub pressed: bool,
    pub index: u8,
    pub value: u8,
}
#[derive(Clone, Copy)]
pub struct AftertouchEvent {
    pub index: u8,
    pub value: u8,
}
#[derive(Clone, Copy, PartialEq, Eq)]
#[repr(u8)]
pub enum MidiPort {
    Daw,
    Midi,
    Din,
}
#[derive(Clone, Copy)]
pub struct MidiEvent {
    pub port: MidiPort,
    pub status: u8,
    pub data1: u8,
    pub data2: u8,
}

#[allow(unused_variables)]
pub trait App {
    fn on_enter(&mut self, host: &mut AppHost<'_>) {}
    fn on_exit(&mut self, host: &mut AppHost<'_>) {}
    fn on_surface(&mut self, host: &mut AppHost<'_>, event: SurfaceEvent) {}
    fn on_surface_raw(&mut self, host: &mut AppHost<'_>, event: SurfaceEvent) {}
    fn on_midi(&mut self, host: &mut AppHost<'_>, event: MidiEvent) {}
    /// Addressed USB-MIDI payload without framing or app ID. Return true
    /// to acknowledge acceptance. Declare "sysex" in the manifest to opt in.
    fn on_sysex(&mut self, host: &mut AppHost<'_>, payload: &[u8]) -> bool {
        false
    }
    fn on_aftertouch(&mut self, host: &mut AppHost<'_>, event: AftertouchEvent) {}
    fn on_tick(&mut self, host: &mut AppHost<'_>) {}
}

pub struct AppHost<'a> {
    api: &'a HostV1,
    exit: bool,
}
pub struct Driver<'a>(&'a HostV1);
pub struct Led<'a>(&'a HostV1);
#[derive(Clone, Copy)]
pub struct Capabilities(u32);
impl Capabilities {
    pub fn surface(self) -> bool {
        self.0 & 1 != 0
    }
    pub fn rgb(self) -> bool {
        self.0 & 2 != 0
    }
    pub fn aftertouch(self) -> bool {
        self.0 & 4 != 0
    }
    pub fn midi(self) -> bool {
        self.0 & 8 != 0
    }
    pub fn sysex(self) -> bool {
        self.0 & abi::CAP_SYSEX as u32 != 0
    }
}
impl AppHost<'_> {
    pub fn driver(&self) -> Driver<'_> {
        Driver(self.api)
    }
    pub fn led(&self) -> Led<'_> {
        Led(self.api)
    }
    pub fn capabilities(&self) -> Capabilities {
        Capabilities((self.api.op)(0, 0, 0))
    }
    pub fn exit(&mut self) {
        self.exit = true;
    }
}
impl Driver<'_> {
    pub fn fill(&self, color: u32) {
        (self.0.op)(1, 0, color);
    }
    pub fn set_led(&self, index: u8, color: u32) {
        (self.0.op)(2, index as u32, color);
    }
    pub fn set_rgb_led(&self, index: u8, r: u8, g: u8, b: u8) {
        self.set_led(
            index,
            u32::from_be_bytes([0, r.min(63) << 2, g.min(63) << 2, b.min(63) << 2]),
        );
    }
    pub fn brightness(&self) -> u8 {
        (self.0.op)(3, 0, 0) as u8
    }
    pub fn set_brightness(&self, value: u8) {
        (self.0.op)(4, 0, value as u32);
    }
    pub fn device_id(&self) -> u8 {
        (self.0.op)(5, 0, 0) as u8
    }
    pub fn highspeed_leds_enabled(&self) -> bool {
        (self.0.op)(6, 0, 0) != 0
    }
    pub fn send_midi(&self, port: MidiPort, data: &[u8]) -> bool {
        unsafe {
            (self.0.midi)(
                self.0.context,
                port as u32,
                data.as_ptr(),
                data.len() as u32,
            ) != 0
        }
    }
}
impl Led<'_> {
    pub fn set(&self, index: u8, color: u32) {
        (self.0.set)(index as u32, color)
    }
    pub fn set_palette(&self, index: u8, value: u8) {
        (self.0.op)(7, index as u32, value as u32);
    }
    pub fn flash(&self, index: u8, color: u32) {
        (self.0.op)(8, index as u32, color);
    }
    pub fn pulse(&self, index: u8, color: u32) {
        (self.0.op)(9, index as u32, color);
    }
    pub fn clear(&self) {
        (self.0.op)(10, 0, 0);
    }
}

#[doc(hidden)]
pub unsafe fn dispatch<T: App>(state: *mut T, api: *const HostV1, kind: u32, data: u32) -> u32 {
    // Read only the fixed prefix until the table length is known.
    unsafe {
        if (*api).version != 1 || ((*api).size as usize) < core::mem::size_of::<HostV1>() {
            return 2;
        }
    }
    let app = unsafe { &mut *state };
    let mut h = AppHost {
        api: unsafe { &*api },
        exit: false,
    };
    let [index, value, a, b] = data.to_le_bytes();
    let surface = SurfaceEvent {
        index,
        value,
        pressed: a != 0,
    };
    match kind {
        0 => app.on_enter(&mut h),
        1 => app.on_exit(&mut h),
        2 => app.on_surface(&mut h, surface),
        3 => app.on_surface_raw(&mut h, surface),
        4 => app.on_midi(
            &mut h,
            MidiEvent {
                port: match index {
                    0 => MidiPort::Daw,
                    1 => MidiPort::Midi,
                    2 => MidiPort::Din,
                    _ => return 2,
                },
                status: value,
                data1: a,
                data2: b,
            },
        ),
        5 => app.on_aftertouch(&mut h, AftertouchEvent { index, value }),
        6 => app.on_tick(&mut h),
        abi::EVENT_SYSEX => {
            // SAFETY: CoreFW lends the descriptor and payload for this call.
            let msg = unsafe { &*(data as *const abi::SysEx) };
            let payload = unsafe { core::slice::from_raw_parts(msg.ptr, msg.len as usize) };
            if !app.on_sysex(&mut h, payload) {
                return abi::REJECTED | h.exit as u32;
            }
        }
        _ => return 2,
    }
    h.exit as u32
}

/// Declare the single, constant-initialized app instance and ABI entry.
#[macro_export]
macro_rules! app {
    ($ty:ty,$init:expr $(,)?) => {
        #[unsafe(no_mangle)]
        pub unsafe extern "aapcs" fn capp_entry(
            api: *const $crate::abi::HostV1,
            kind: u32,
            data: u32,
        ) -> u32 {
            static mut STATE: $ty = $init;
            unsafe { $crate::dispatch(&raw mut STATE, api, kind, data) }
        }
        #[panic_handler]
        fn panic(_: &core::panic::PanicInfo) -> ! {
            loop {
                core::hint::spin_loop()
            }
        }
    };
}
