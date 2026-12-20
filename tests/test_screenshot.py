import ctypes
import os
import pathlib
import re
import struct
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
NOT_FOUND = 0xFFFFFFFF


def shell_images(root):
    for path in sorted(pathlib.Path(root).rglob("shell.elf")):
        version = re.search(r"/3\.(\d{2})", str(path))
        if not version or int(version[1]) < 60:
            continue
        data = path.read_bytes()
        header = struct.unpack_from("<16sHHIIIIIHHHHHH", data)
        segments = [struct.unpack_from("<IIIIIIII", data,
                    header[5] + i * header[9]) for i in range(header[10])]
        text = next(segment for segment in segments
                    if segment[0] == 1 and segment[6] & 1)
        offset = text[1]
        if not offset:
            # Internal fs_dec images have overlapping/zero p_offset values.
            # Their module-info record identifies the real payload position.
            offset = data.find(b"SceShell\0") - 4 - (header[4] & 0x3FFFFFFF)
            assert 0 < offset < 0x1000, path
        nid = struct.unpack_from("<I", data,
                                 offset + (header[4] & 0x3FFFFFFF) + 52)[0]
        assert nid, path
        yield path, text[2], data[offset:offset + text[4]], nid


class ScreenshotTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        library = pathlib.Path(cls.temp.name) / "screenshot.so"
        subprocess.run(["cc", "-std=c99", "-Wall", "-Wextra", "-Werror",
                        "-shared", "-fPIC", str(ROOT / "src/screenshot_resolve.c"),
                        "-o", str(library)], check=True)
        cls.library = ctypes.CDLL(str(library))
        cls.resolve = cls.library.screenshot_find_request
        cls.resolve.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_uint32]
        cls.resolve.restype = ctypes.c_uint32

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def find(self, data, address=0x81000000):
        return self.resolve(ctypes.create_string_buffer(bytes(data)),
                            len(data), address)

    @staticmethod
    def fixture(address=0x81000000):
        data = bytearray(512)
        code = bytearray.fromhex(
            "10b5031c47f26c60c8f2461048b14df258514af6a702"
            "c8f25011c8f2141211f354ed10bd")

        def move(offset, opcode, reg, value):
            first = opcode | ((value >> 12) & 15) | ((value >> 1) & 0x400)
            second = ((value << 4) & 0x7000) | (reg << 8) | (value & 255)
            struct.pack_into("<HH", code, offset, first, second)

        move(14, 0xF240, 1, (address + 256) & 0xFFFF)
        move(22, 0xF2C0, 1, (address + 256) >> 16)
        move(18, 0xF240, 2, (address + 33) & 0xFFFF)
        move(26, 0xF2C0, 2, (address + 33) >> 16)
        data[64:100] = code
        data[256:274] = b"ScreenShotCapture\0"
        return data

    def test_dispatcher_is_found_at_relocated_addresses(self):
        for address in (0x81000000, 0x83200000, 0x91000000):
            with self.subTest(address=hex(address)):
                self.assertEqual(self.find(self.fixture(address), address), 64)

    def test_wrong_event_callback_and_ambiguous_code_are_rejected(self):
        data = self.fixture()
        data[256] = ord("X")
        self.assertEqual(self.find(data), NOT_FOUND)
        data = self.fixture()
        data[64 + 18 + 2] &= 0xFE  # Non-Thumb callback.
        self.assertEqual(self.find(data), NOT_FOUND)
        data = self.fixture()
        data[128:164] = data[64:100]
        self.assertEqual(self.find(data), NOT_FOUND)
        self.assertEqual(self.find(data[:80]), NOT_FOUND)
        self.assertEqual(self.find(b""), NOT_FOUND)

    @unittest.skipUnless(os.environ.get("VITACOMPANION_FIRMWARE_ROOT"),
                         "Set VITACOMPANION_FIRMWARE_ROOT to audit firmware images")
    def test_available_360_and_newer_firmware_images(self):
        images = list(shell_images(os.environ["VITACOMPANION_FIRMWARE_ROOT"]))
        self.assertTrue(images)
        categories = set()
        for path, address, code, nid in images:
            with self.subTest(path=str(path), nid=hex(nid)):
                self.assertNotEqual(self.find(code, address), NOT_FOUND)
                categories.add("internal" if "/SCE/" in str(path)
                               else path.parts[path.parts.index("external") + 1])
        self.assertEqual(categories, {"official", "devkit", "testkit", "internal"})
        print(f"Native screenshot dispatcher verified in {len(images)} firmware images")
