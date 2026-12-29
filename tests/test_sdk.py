import json
import subprocess
import sys
import unittest
from struct import pack_into
from zlib import crc32

from capp import PROFILES, ROOT, compatibility, parse
from corefw import PREFIX, Client, decode, encode
from package import mode_color


class SdkTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        for args in (["--probe"], []):
            result = subprocess.check_output(
                [sys.executable, "package.py", "--json", *args], cwd=ROOT
            )
            info = json.loads(result)["app"]
            name = info["id"]
            blob = (ROOT / f"dist/{name}.capp").read_bytes()
            if parse(blob) != info:
                raise AssertionError("inconsistent package report")
            setattr(cls, name, blob)

    def test_layout(self):
        glow = parse(self.glow)
        self.assertEqual(glow["ram"], 0)
        self.assertTrue(all(not compatibility(glow, p)["errors"] for p in PROFILES))
        probe = parse(self.probe)
        for key in ("relocations", "data", "bss", "constants"):
            self.assertGreater(probe[key], 0)
        for p in PROFILES:
            self.assertEqual(compatibility(probe, p)["code_ram"] == 0, p["xip"])
            self.assertIn(
                "RAM_LIMIT", compatibility(dict(probe, ram=p["ram"] + 1), p)["errors"]
            )

    def test_mode_color(self):
        self.assertEqual(parse(self.glow)["color"], "#00ff80")
        self.assertEqual(mode_color({"color": "#ABCdef"}), bytes.fromhex("abcdef"))
        for color in ("#000000", "#123", "00ff00", "#12345g", 123, None):
            with self.assertRaisesRegex(ValueError, "color"):
                mode_color({"color": color})
        legacy = bytearray(self.glow)
        legacy[25:28] = bytes(3)
        pack_into("<I", legacy, 28, crc32(legacy[32:], crc32(legacy[:28])))
        self.assertEqual(parse(legacy)["color"], "#" + mode_color({}).hex())

    def test_corruption(self):
        bad = bytearray(self.probe)
        bad[-2:] = b"\xff\xff"
        with self.assertRaisesRegex(ValueError, "checksum"):
            parse(bad)
        pack_into("<I", bad, 28, crc32(bad[32:], crc32(bad[:28])))
        with self.assertRaisesRegex(ValueError, "relocation"):
            parse(bad)

    def test_wire(self):
        for n in range(457):
            data = bytes(i & 255 for i in range(n))
            encoded = encode(data)
            self.assertTrue(all(v < 128 for v in encoded))
            self.assertEqual(decode(encoded), data)
        for invalid in [b"\x00", b"\x04\x00", b"\x00\x80"]:
            with self.assertRaises(ValueError):
                decode(invalid)

    def test_lost_ack(self):
        frames = []

        def exchange(frame, expected):
            frames.append(frame)
            if len(frames) == 1:
                raise TimeoutError()
            self.assertTrue(frame.startswith(PREFIX + b"\x04"))
            self.assertEqual(frames[0], frame)
            return expected + b"\x00" + encode(b"ok") + b"\xf7"

        self.assertEqual(Client(exchange).request("DATA", bytes(456)), b"ok")
