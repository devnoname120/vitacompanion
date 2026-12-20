import os
import pathlib
import struct
import unittest

from test_screenshot import shell_images


def exports(path, name):
    data = path.read_bytes()
    header = struct.unpack_from("<16sHHIIIIIHHHHHH", data)
    segments = [list(struct.unpack_from("<IIIIIIII", data,
                header[5] + i * header[9])) for i in range(header[10])]
    text = next(segment for segment in segments
                if segment[0] == 1 and segment[6] & 1)
    if text[1] == 0:
        text[1] = data.find(name.encode() + b"\0") - 4 - (header[4] & 0x3FFFFFFF)
        assert 0 < text[1] < 0x1000, path

    def offset(address):
        for segment in segments:
            if segment[0] == 1 and segment[2] <= address < segment[2] + segment[4]:
                return segment[1] + address - segment[2]
        raise AssertionError((path, hex(address)))

    module = text[1] + (header[4] & 0x3FFFFFFF)
    top, end = struct.unpack_from("<II", data, module + 36)
    result = set()
    while top < end:
        entry = struct.unpack_from("<HBBHHIIIIII", data, text[1] + top)
        assert entry[0] & 0xFF == 32, (path, entry)
        nids = offset(entry[9])
        functions = offset(entry[10])
        for index in range(entry[4]):
            nid = struct.unpack_from("<I", data, nids + index * 4)[0]
            address = struct.unpack_from("<I", data, functions + index * 4)[0]
            # Verify the exported target is backed by executable image bytes.
            assert any(p[0] == 1 and p[6] & 1 and
                       p[2] <= (address & ~1) < p[2] + p[4] for p in segments)
            result.add((entry[7], nid))
        top += 32
    return result


@unittest.skipUnless(os.environ.get("VITACOMPANION_FIRMWARE_ROOT"),
                     "Set VITACOMPANION_FIRMWARE_ROOT to audit firmware images")
class RecordingFirmwareTests(unittest.TestCase):
    def test_new_controller_and_clock_imports_exist_in_all_available_firmware(self):
        images = list(shell_images(os.environ["VITACOMPANION_FIRMWARE_ROOT"]))
        self.assertTrue(images)
        verified = 0
        for shell, _, _, _ in images:
            fs = next(parent for parent in shell.parents if parent.name == "fs_dec")
            ctrl_path = fs / "os0/kd/bootimage/ctrl.skprx.elf"
            if not ctrl_path.is_file():
                ctrl_path = fs / "os0/kd/bootimage/ctrl.skprx"
            thread_path = fs / "os0/kd/threadmgr.elf"
            if not ctrl_path.is_file() or not thread_path.is_file():
                continue  # Kernel payload unavailable in this dump.
            with self.subTest(firmware=str(fs)):
                ctrl = exports(ctrl_path, "SceCtrl")
                for nid in (0x145B13BC, 0x80F5E418, 0xEA1D3A34, 0xDA07E970):
                    self.assertIn((0x7823A5D1, nid), ctrl)
                thread = exports(thread_path, "SceKernelThreadMgr")
                for nid in (0x9DCB4B7A, 0xF4EE4FA9):
                    self.assertIn((0xE2C40624, nid), thread)
                verified += 1
        self.assertGreater(verified, 0)
        print(f"Recording input/clock exports verified in {verified} complete firmware images")
