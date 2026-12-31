"""CoreFW files and addressed app messages over USB-MIDI SysEx."""

import time
from contextlib import ExitStack, contextmanager
from struct import pack, unpack, unpack_from
from zlib import crc32

from capp import ID, PROFILES, compatibility, parse

PREFIX = bytes.fromhex("F0 00 20 29 02 7F")
CAPABILITY = PREFIX + bytes.fromhex("02 01 F7")
OPS = [
    "INFO",
    "USAGE",
    "LIST",
    "STAT",
    "READ",
    "PREFLIGHT",
    "BEGIN",
    "DATA",
    "COMMIT",
    "ABORT",
    "MKDIR",
    "REMOVE",
]
ERRORS = [
    "OK",
    "UNSUPPORTED",
    "NOT_MOUNTED",
    "BUSY",
    "INTERRUPT",
    "IO",
    "TIMEOUT",
    "WRONG_CHIP",
    "UNKNOWN_MEDIA",
    "CORRUPT",
    "NOT_FOUND",
    "ALREADY_EXISTS",
    "NOT_DIRECTORY",
    "IS_DIRECTORY",
    "NOT_EMPTY",
    "TOO_LARGE",
    "NO_SPACE",
    "INVALID_PATH",
    "BOUNDS",
    "BUFFER_TOO_SMALL",
    "FRAGMENTED",
    "INCOMPATIBLE",
    "STALE",
]
CATEGORIES = ["apps", "data", "components", "palettes", "settings", "other", "system"]


class DeviceError(RuntimeError):
    def __init__(self, op, status):
        self.code = ERRORS[status] if status < len(ERRORS) else f"ERROR_{status}"
        super().__init__(f"{op}: {self.code}")


def encode(data):
    out = bytearray()
    for i in range(0, len(data), 7):
        group = data[i : i + 7]
        out.append(sum((v >> 7) << j for j, v in enumerate(group)))
        out.extend(v & 127 for v in group)
    return bytes(out)


def decode(data):
    if any(v > 127 for v in data):
        raise ValueError("invalid SysEx data byte")
    out = bytearray()
    for i in range(0, len(data), 8):
        group = data[i + 1 : i + 8]
        if not group or data[i] >> len(group):
            raise ValueError("invalid seven-bit encoding")
        out.extend(v | (((data[i] >> j) & 1) << 7) for j, v in enumerate(group))
    return bytes(out)


class Client:
    def __init__(self, exchange):
        self.exchange = exchange
        self.seq = 0

    def send_app(self, app_id, payload=b""):
        """Send one 7-bit payload. A timeout leaves acceptance unknown."""
        if not ID.fullmatch(app_id):
            raise ValueError("invalid app ID")
        address = app_id.encode("ascii")
        payload = bytes(payload)
        if len(address) + len(payload) + 11 > 600 or any(v > 127 for v in payload):
            raise ValueError("invalid app SysEx payload")
        self.seq = (self.seq + 1) % 128
        tag = bytes((1, self.seq))
        frame = (
            PREFIX + b"\x06" + tag + bytes([len(address)]) + address + payload + b"\xf7"
        )
        expected = PREFIX + b"\x07" + tag
        reply = self.exchange(frame, expected)
        if len(reply) != 11 or not reply.startswith(expected) or reply[-1] != 247:
            raise ValueError("invalid app reply")
        if reply[9] == 1:
            raise RuntimeError(f"no active SysEx receiver for {app_id}")
        if reply[9] == 2:
            raise RuntimeError(f"{app_id} rejected the payload")
        if reply[9] != 0:
            raise ValueError("unknown app status")

    def request(self, op, payload=b""):
        self.seq = (self.seq + 1) % 128
        tag = bytes((1, OPS.index(op), self.seq))
        request = PREFIX + b"\x04" + tag + encode(payload) + b"\xf7"
        expected = PREFIX + b"\x05" + tag
        if len(payload) > 456:
            raise ValueError("request exceeds RX limit")
        for attempt in range(3):
            try:
                reply = self.exchange(request, expected)
                break
            except TimeoutError:
                if attempt == 2 or op not in (
                    "DATA",
                    "INFO",
                    "STAT",
                    "READ",
                    "LIST",
                    "USAGE",
                    "PREFLIGHT",
                ):
                    raise
        if not reply.startswith(expected) or len(reply) < 12 or reply[-1] != 247:
            raise ValueError("invalid reply")
        if reply[10]:
            raise DeviceError(op, reply[10])
        return decode(reply[11:-1])

    def info(self):
        id_, abi, caps, xip, mounted, running, size, ram = unpack(
            "<6BHH", self.request("INFO")
        )
        profiles = [p for p in PROFILES if p["id"] == id_]
        if not profiles:
            raise ValueError(f"unknown device {id_}")
        return dict(
            profiles[0],
            abi=abi,
            caps=caps,
            xip=bool(xip),
            mounted=bool(mounted),
            running=bool(running),
            package=size,
            ram=ram,
        )

    def usage(self):
        words = unpack("<20I", self.request("USAGE"))
        result = dict(
            zip(
                [
                    "generation",
                    "capacity",
                    "available",
                    "reserved",
                    "catalog_free",
                    "contiguous",
                ],
                words,
            )
        )
        result["allocated"] = dict(zip(CATEGORIES, words[6:13]))
        result["logical"] = dict(zip(CATEGORIES, words[13:]))
        return result

    def list(self, path="/"):
        gen = skip = 0
        while True:
            data = self.request("LIST", pack("<II", gen, skip) + path.encode())
            (gen,) = unpack_from("<I", data)
            if len(data) == 4:
                return
            pos = 4
            while pos < len(data):
                n, flags, size, allocated = unpack_from("<BBII", data, pos)
                pos += 10
                yield {
                    "name": data[pos : pos + n].decode(),
                    "size": size,
                    "allocated": allocated,
                    "flags": flags,
                }
                pos += n
                skip += 1

    def stat(self, path):
        return dict(
            zip(
                ("generation", "size", "allocated", "flags", "crc"),
                unpack("<IIIBI", self.request("STAT", path.encode())),
            )
        )

    def read(self, path):
        meta = self.stat(path)
        if meta["flags"] & 1:
            raise IsADirectoryError(path)
        data = bytearray()
        while len(data) < meta["size"]:
            part = self.request(
                "READ", pack("<II", meta["generation"], len(data)) + path.encode()
            )
            if not part:
                raise ValueError("short read")
            data.extend(part)
        if len(data) != meta["size"] or crc32(data) != meta["crc"]:
            raise ValueError("file verification failed")
        return bytes(data)

    def mkdir(self, path):
        self.request("MKDIR", path.encode())

    def remove(self, path):
        self.request("REMOVE", path.encode())

    def preflight(self, path, size):
        blocks, spare, replace = unpack(
            "<IIB", self.request("PREFLIGHT", pack("<I", size) + path.encode())
        )
        return {
            "blocks": blocks,
            "spare_blocks": spare,
            "replacing": bool(replace),
            "update_space_low": spare < blocks,
        }

    def write(self, path, data):
        expected = crc32(data)
        transfer = self.request(
            "BEGIN", pack("<II", len(data), expected) + path.encode()
        )
        try:
            for offset in range(0, len(data), 448):
                chunk = data[offset : offset + 448]
                ack = self.request("DATA", transfer + pack("<I", offset) + chunk)
                if ack != transfer + pack("<I", offset + len(chunk)):
                    raise ValueError("unexpected offset")
            try:
                self.request("COMMIT", transfer)
            except TimeoutError:
                pass  # The root may already be published. Verify before retrying.
            result = self.stat(path)
            if result["size"] != len(data) or result["crc"] != expected:
                raise ValueError("installation could not be verified")
            return result
        except BaseException:
            try:
                self.request("ABORT", transfer)
            except (RuntimeError, OSError):
                pass
            raise

    def install(self, blob, check=False, notify=None):
        app = parse(blob)
        profile = self.info()
        matrix = compatibility(app, profile)
        if matrix["errors"] or not profile["mounted"]:
            raise ValueError(", ".join(matrix["errors"] or ["NOT_MOUNTED"]))
        path = "/apps/" + app["id"] + ".capp"
        report = {
            "device": profile,
            "path": path,
            "usage": self.usage(),
            "size": len(blob),
        }
        try:
            old = self.stat(path)
        except DeviceError as exc:
            if exc.code != "NOT_FOUND":
                raise
            old = None
        if old and old["size"] == len(blob) and old["crc"] == app["crc"]:
            return dict(report, status="UNCHANGED")
        report.update(self.preflight(path, len(blob)))
        if notify:
            notify(report)
        if check:
            return dict(report, status="BUSY" if profile["running"] else "OK")
        if profile["running"]:
            raise RuntimeError("BUSY: exit the running app first")
        return dict(report, status="INSTALLED", file=self.write(path, blob))


@contextmanager
def connect(device=None, port=None):
    """Probe only launchpad MIDI ports. A matching CoreFW reply is mandatory."""
    import mido

    with ExitStack() as stack:
        inputs, outputs = mido.get_input_names(), mido.get_output_names()
        matches = []
        for name in outputs:
            upper = name.upper()
            if "DAW" in upper or (port and name != port):
                continue
            if not port and not any(
                tag in upper
                for tag in (
                    "LAUNCHPAD",
                    "LPX",
                    "LPPRO",
                    "LPMINI",
                    "PRO (MIDI)",
                    "MK2 (MIDI)",
                )
            ):
                continue
            pairs = [p for p in inputs if p == name]
            if not pairs:
                pairs = [p for p in inputs if p.replace("MIDIIN", "MIDIOUT") == name]
            if len(pairs) != 1:
                continue
            rx = stack.enter_context(mido.open_input(pairs[0]))
            tx = stack.enter_context(mido.open_output(name))

            def exchange(data, prefix, timeout=3.0, tx=tx, rx=rx):
                tx.send(mido.Message.from_bytes(data))
                end = time.monotonic() + timeout
                while time.monotonic() < end:
                    msg = rx.poll()
                    if msg is None:
                        time.sleep(0.001)
                    elif msg.type == "sysex" and bytes(msg.bytes()).startswith(prefix):
                        return bytes(msg.bytes())
                raise TimeoutError(f"no reply from {tx.name}")

            try:
                caps = exchange(CAPABILITY, PREFIX + b"\x03\x01", 0.6)
                if len(caps) != 15 or not caps[12] & 32:
                    continue
                client = Client(exchange)
                info = client.info()
                if info["id"] == caps[8] and (
                    device is None or device == info["model"]
                ):
                    matches.append((name, client))
            except TimeoutError:
                continue
        if len(matches) != 1:
            raise RuntimeError(
                f"expected one CoreFW MIDI port, found {[n for n, _ in matches]}. Select --port or --device."
            )
        yield matches[0][1]
