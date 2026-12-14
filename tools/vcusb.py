#!/usr/bin/env python3
"""Talks to vitacompanion over USB. No dependencies beyond Python 3.8.

  vcusb.py ping
  vcusb.py cmd "launch VITASHELL"
  vcusb.py ls ux0:data
  vcusb.py get ux0:data/file.bin [local]
  vcusb.py put local ux0:data/file.bin
  vcusb.py mkdir|rm ux0:data/dir
  vcusb.py mv ux0:data/old ux0:data/new

The port is detected automatically; set VCUSB_PORT to override it.
"""
import glob
import itertools
import os
import struct
import sys
import time

BLOCK = 512
CHUNK = 64 * 1024
PIECE = 10 * BLOCK
REQUEST = struct.Struct('<4sIIIQQ480s')
ACK = b'VCA1'.ljust(BLOCK, b'\0')
REPLY = struct.Struct('<4sIiIQQ')
PING, COMMAND, GET, PUT, LIST, STAT, MKDIR, DELETE, RENAME = range(9)


class UsbError(Exception):
    pass


class WindowsPort:
    def __init__(self, name):
        import ctypes
        from ctypes import wintypes
        self.ct, self.wt = ctypes, wintypes
        k = self.k = ctypes.WinDLL('kernel32', use_last_error=True)
        k.CreateFileW.restype = wintypes.HANDLE
        k.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD,
            wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
            wintypes.HANDLE]
        for f in (k.ReadFile, k.WriteFile):
            f.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                ctypes.POINTER(wintypes.DWORD), ctypes.c_void_p]
        k.SetCommTimeouts.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
        k.SetupComm.argtypes = [wintypes.HANDLE, wintypes.DWORD,
            wintypes.DWORD]
        k.PurgeComm.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k.CloseHandle.argtypes = [wintypes.HANDLE]
        self.h = k.CreateFileW('\\\\.\\' + name, 0xC0000000, 0, None, 3, 0,
            None)
        if self.h in (None, wintypes.HANDLE(-1).value):
            raise UsbError('cannot open %s: %s' % (name,
                ctypes.WinError(ctypes.get_last_error())))
        k.SetupComm(self.h, 1 << 18, 1 << 18)
        # Reads return as soon as some data is there, or after one second.
        timeouts = (wintypes.DWORD * 5)(0xFFFFFFFF, 0xFFFFFFFF, 1000, 0,
            20000)
        k.SetCommTimeouts(self.h, timeouts)
        self.flush()

    def flush(self):
        self.k.PurgeComm(self.h, 0xF)

    def read(self, size):
        buffer = self.ct.create_string_buffer(size)
        got = self.wt.DWORD()
        if not self.k.ReadFile(self.h, buffer, size, self.ct.byref(got),
                None):
            raise UsbError('read: %s' % self.ct.WinError(
                self.ct.get_last_error()))
        return buffer.raw[:got.value]

    def write(self, data):
        while data:
            sent = self.wt.DWORD()
            if not self.k.WriteFile(self.h, bytes(data), len(data),
                    self.ct.byref(sent), None):
                raise UsbError('write: %s' % self.ct.WinError(
                    self.ct.get_last_error()))
            if sent.value == 0:
                raise UsbError('write timed out')
            data = data[sent.value:]

    def close(self):
        self.k.CloseHandle(self.h)

    @staticmethod
    def find():
        import winreg
        found = []
        for device in ('PID_1337&MI_04', 'PID_1338'):
            found += WindowsPort.port_names(
                r'SYSTEM\CurrentControlSet\Enum\USB\VID_054C&' + device)
        present = set()
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                    r'HARDWARE\DEVICEMAP\SERIALCOMM') as key:
                for i in itertools.count():
                    try:
                        present.add(winreg.EnumValue(key, i)[1])
                    except OSError:
                        break
        except OSError:
            pass
        return [p for p in found if p in present]

    @staticmethod
    def port_names(base):
        import winreg
        found = []
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, base) as key:
                for i in itertools.count():
                    try:
                        name = winreg.EnumKey(key, i)
                    except OSError:
                        break
                    try:
                        with winreg.OpenKey(key,
                                name + r'\Device Parameters') as p:
                            found.append(winreg.QueryValueEx(p,
                                'PortName')[0])
                    except OSError:
                        pass
        except OSError:
            pass
        return found


class UnixPort:
    def __init__(self, name):
        import termios
        import tty
        self.fd = os.open(name, os.O_RDWR | os.O_NOCTTY)
        tty.setraw(self.fd)
        termios.tcflush(self.fd, termios.TCIOFLUSH)

    def flush(self):
        import termios
        termios.tcflush(self.fd, termios.TCIOFLUSH)

    def read(self, size):
        import select
        if not select.select([self.fd], [], [], 1)[0]:
            return b''
        return os.read(self.fd, size)

    def write(self, data):
        while data:
            data = data[os.write(self.fd, data):]

    def close(self):
        os.close(self.fd)

    @staticmethod
    def find():
        return (glob.glob('/dev/serial/by-id/*VitaCompanion*') or
            glob.glob('/dev/serial/by-id/*vitastream*') or
            glob.glob('/dev/cu.usbmodem*VCOMPUSB*') or
            glob.glob('/dev/cu.usbmodem*vitastream*'))


class Vita:
    def __init__(self, port=None):
        kind = WindowsPort if os.name == 'nt' else UnixPort
        port = port or os.environ.get('VCUSB_PORT')
        ports = [port] if port else kind.find()
        if not ports:
            raise UsbError('Vita not found on USB')
        # A port left behind by an earlier connection can still be listed
        # (Windows keeps it while a program holds it open): try each one.
        for i, port in enumerate(ports):
            try:
                self._open(kind, port, 8 if i == len(ports) - 1 else 2)
                return
            except UsbError:
                if i == len(ports) - 1:
                    raise

    def _open(self, kind, port, attempts):
        self.name = port
        self.port = kind(port)
        self.sequence = int(time.time() * 1000) & 0xFFFFFF
        self.buffer = b''
        for attempt in range(attempts):
            try:
                self.request(PING, timeout=1.5)
                return
            except UsbError:
                if attempt == attempts - 1:
                    self.port.close()
                    raise

    def close(self):
        self.port.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def _read(self, size, timeout):
        end = time.monotonic() + timeout
        parts, have = [self.buffer[:size]], len(self.buffer[:size])
        self.buffer = self.buffer[size:]
        while have < size:
            data = self.port.read(min(size - have, 1 << 18))
            if data:
                parts.append(data)
                have += len(data)
                end = time.monotonic() + timeout
            elif time.monotonic() > end:
                raise UsbError('no answer from the Vita')
        return b''.join(parts)

    def reply(self, timeout):
        """Waits for the reply to the last request, skipping stale data."""
        end = time.monotonic() + timeout
        data = b''
        while True:
            if len(data) < REPLY.size:
                data += self._read(REPLY.size - len(data),
                    max(end - time.monotonic(), 0.1))
            magic, sequence, result, _, size, _ = REPLY.unpack(data)
            if magic == b'VCR1' and sequence == self.sequence:
                if result < 0:
                    raise UsbError('error 0x%08X' % (result & 0xFFFFFFFF))
                return result, size
            data = data[1:]
            if time.monotonic() > end:
                raise UsbError('no answer from the Vita')

    def request(self, op, text=b'', size=0, offset=0, timeout=20):
        if isinstance(text, str):
            text = text.encode('utf8')
        if len(text) >= 480:
            raise UsbError('text too long')
        self.sequence = (self.sequence + 1) & 0xFFFFFFFF
        self.port.write(REQUEST.pack(b'VCU1', self.sequence, op, 0, size,
            offset, text))
        return self.reply(timeout)

    def stream(self, size):
        left = size
        while left:
            data = self._read(min(left, PIECE), 20)
            self.port.write(ACK)
            left -= len(data)
            yield data
        if size and size % BLOCK == 0:
            self._read(1, 5)

    def data(self, op, text):
        return b''.join(self.stream(self.request(op, text, timeout=60)[1]))

    def command(self, text):
        return self.data(COMMAND, text).decode('utf8', 'replace')

    def list(self, path):
        for line in self.data(LIST, path).decode('utf8').splitlines():
            kind, size, name = line.split('\t', 2)
            yield kind, int(size), name

    def get(self, path, local):
        size = self.request(GET, path)[1]
        with open(local + '.part', 'wb') as f:
            for data in self.stream(size):
                f.write(data)
        os.replace(local + '.part', local)
        return size

    def put(self, local, path):
        size = os.path.getsize(local)
        with open(local, 'rb') as f:
            self.request(PUT, path, size=size)
            left = size
            while left:
                data = f.read(min(left, CHUNK))
                if not data:
                    raise UsbError('file changed while sending')
                left -= len(data)
                self.port.write(data + bytes(-len(data) % BLOCK))
        self.reply(60)
        return size

    def rename(self, old, new):
        return self.request(RENAME, old.encode('utf8') + b'\0' +
            new.encode('utf8'))


def timed(action, *args):
    start = time.monotonic()
    size = action(*args)
    seconds = max(time.monotonic() - start, 1e-3)
    print('%d bytes, %.1f MB/s' % (size, size / seconds / 1e6))


def main(args):
    if not args:
        sys.exit(__doc__)
    action, rest = args[0], args[1:]
    with Vita() as vita:
        if action == 'ping':
            print('connected on', vita.name)
        elif action == 'cmd':
            print(vita.command(' '.join(rest)), end='')
        elif action == 'ls':
            for kind, size, name in sorted(vita.list(rest[0])):
                print('%12s  %s' % ('<dir>' if kind == 'd' else size, name))
        elif action == 'get':
            timed(vita.get, rest[0], rest[1] if len(rest) > 1 else
                rest[0].replace(':', '/').rsplit('/', 1)[-1])
        elif action == 'put':
            timed(vita.put, rest[0], rest[1])
        elif action == 'mkdir':
            vita.request(MKDIR, rest[0])
        elif action == 'rm':
            vita.request(DELETE, rest[0])
        elif action == 'mv':
            vita.rename(rest[0], rest[1])
        else:
            sys.exit(__doc__)


if __name__ == '__main__':
    try:
        main(sys.argv[1:])
    except UsbError as error:
        sys.exit('vcusb: %s' % error)
