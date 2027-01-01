# USB connection

`usb on` turns the console into a USB serial port (CDC ACM), so that commands
and files can go through the cable when there is no Wi-Fi. Windows 10 and
later, macOS and Linux need no driver. `usb off` restores the stock USB driver
(content manager).

`config usb auto` also does it 15 seconds after every boot, and `config usb manual`
undoes that (`usb auto` and `usb manual` still work). This is kept in
`ur0:tai/vitacompanion/vitacompanion.cfg` as `usb=auto` or `usb=manual`.
`usb status` shows the current state.

`tools/vcusb.py` is the client. It needs Python 3.8 and nothing else:

```
python tools/vcusb.py ping
python tools/vcusb.py cmd "launch VITASHELL"
python tools/vcusb.py put eboot.bin ux0:app/ABCD00001/eboot.bin
python tools/vcusb.py get ux0:data/log.txt
python tools/vcusb.py ls ux0:data
```

While it is on, the stock USB connection and the USB mode of other homebrews
are not available.

## Together with vitastream

[vitastream](https://github.com/devnoname120/vitastream) streams the screen and
the sound over the same cable. With a version that has a serial port, copy
`vitastream.skprx` to `ur0:tai` and run `usb video`: it loads the plugin, which
takes over the USB connection, and commands and files go through its serial
port. It stays loaded until the next reboot. The same happens on its own if
vitastream is in the taiHEN configuration.

## Protocol

All numbers are little-endian. The host sends one 512-byte request:

| Offset | Size | Content                                        |
| ------ | ---- | ---------------------------------------------- |
| 0      | 4    | `VCU1`                                         |
| 4      | 4    | sequence number, echoed in the replies         |
| 8      | 4    | operation                                      |
| 12     | 4    | 0                                              |
| 16     | 8    | size                                           |
| 24     | 8    | offset                                         |
| 32     | 480  | path or command, NUL-terminated UTF-8          |

The console answers with a 32-byte reply, possibly followed by data:

| Offset | Size | Content                                        |
| ------ | ---- | ---------------------------------------------- |
| 0      | 4    | `VCR1`                                         |
| 4      | 4    | sequence number of the request                 |
| 8      | 4    | result, negative on error                      |
| 12     | 4    | 0                                              |
| 16     | 8    | size of the data that follows                  |
| 24     | 8    | 0                                              |

| Operation   | Request                          | Reply                    |
| ----------- | -------------------------------- | ------------------------ |
| 0 ping      |                                  |                          |
| 1 command   | command                          | text                     |
| 2 get       | path, offset, size (0 = all)     | contents                 |
| 3 put       | path, size                       | see below                |
| 4 list      | directory                        | `d`/`f`, size, name lines, separated by tabs |
| 5 stat      | path                             | result 0 file, 1 directory; size of the file |
| 6 mkdir     | path                             |                          |
| 7 delete    | file or empty directory          |                          |
| 8 rename    | two NUL-terminated paths         |                          |

- **put**: the console replies once when it is ready, the host sends the
  contents padded with zeros to a multiple of 512 bytes, and the console
  replies again when the file is complete. The file is written under a
  temporary name first.
- **Data from the console** comes in 5120-byte pieces. The host acknowledges
  each piece with a 512-byte block that starts with `VCA1`; at most two pieces
  are in flight. If the size is a multiple of 512, one extra byte follows the
  data.
- Both directions are byte streams: USB packet boundaries carry no meaning. The
  host may split or join blocks, but a request that stays incomplete for a
  second is dropped.
