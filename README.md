# Vitacompanion

Vitacompanion is a user module which makes developing homebrews for the PS Vita device easier. It:

- Opens a FTP server on port 1337
- Listens to commands on port 1338
- Optionally does both over a USB cable, without a network
- Simulates controller and touch input through a small kernel module

# Build

```bash
mkdir build
cd build
cmake ..
make
```

For a side-by-side test build that does not replace the canonical
`1337`/`1338` service, configure distinct ports and a distinct module name:

```bash
cmake .. \
  -DVITACOMPANION_FTP_PORT=1340 \
  -DVITACOMPANION_CMD_PORT=1341 \
  -DVITACOMPANION_MODULE_NAME=vitacompanion_test
make
```

# Install

Run VitaShell on your PS Vita, press SELECT to activate the FTP server and
create the folder `ur0:/tai/vitacompanion`. Copy `vitacompanion.suprx`,
`vitacompanion_kernel.skprx` and `vitacompanion_settings.suprx` to it, and add
them to `ur0:/tai/config.txt`:

```
*KERNEL
ur0:tai/vitacompanion/vitacompanion_kernel.skprx

*main
ur0:tai/vitacompanion/vitacompanion.suprx

*NPXS10015
ur0:tai/vitacompanion/vitacompanion_settings.suprx
```

The last one is optional: it adds a page for the [settings](#settings) to the
Settings app. It is only loaded while that app is open.

The kernel and user modules are loaded separately by taiHEN. The kernel module is required
because the user module imports its input API; the user module does not load
the kernel module itself. Always replace all of them together, and reboot
afterwards so older copies are not left resident in memory.

Up to version 1.14 the files were in `ur0:/tai` itself. That still works. To move
them to the folder, change their lines in `config.txt` rather than adding new ones,
and delete the old copies after a reboot. VitaCompanion moves its settings by
itself.

# Memory allocation

The user plugin provides its own 448 KiB C heap because it is an injected
`-nostdlib` module. At startup it allocates a cached
`SCE_KERNEL_MEMBLOCK_TYPE_USER_RWDATA` block in the host process, obtains its
mapped base, and creates a SceLibKernel mspace over that block. `malloc`,
`calloc`, `realloc`, and `free` use that mspace. Module shutdown destroys the
mspace before freeing the memblock.

This memory is charged to the host process's normal Sysmem budget.
VitaCompanion does not create a separate memory domain. The FTP server always
keeps the thread of the next client ready, with its 16 KiB stack, so that a
client can still connect when the host process has run out of memory.

# Build configuration

Production builds should use `CMAKE_BUILD_TYPE=Release` and leave
`VITACOMPANION_ENABLE_LOGGING` set to its default value, `OFF`. With logging
disabled, VitaCompanion and the embedded FTP server compile out their logging
calls and format strings rather than merely leaving callbacks unset.

For example:

```sh
cmake -S . -B build/release \
  -DCMAKE_BUILD_TYPE=Release \
  -DVITACOMPANION_ENABLE_LOGGING=OFF
cmake --build build/release
```

# Usage

## FTP server

You can upload stuff to your vita by running:
```
curl -q -T somefile.zip ftp://IP_TO_VITA:1337/ux0:/somedir/somefile.zip
```
Or you can use your regular FTP client. The server accepts both Vita-style
paths such as `ux0:/somedir/` and FTP absolute paths such as `/ux0:/somedir/`.
It supports passive mode with `PASV`/`EPSV`, unrestricted IPv4 active mode
with `PORT`/`EPRT`, modern and traditional directory listings, ASCII and binary
transfers, file metadata, and transfer restart/append commands for compatibility
with generic FTP clients.

Up to four binary uploads or downloads can run concurrently, each with a 64 KiB
buffer. One buffer is always reserved in the plugin's heap, so that a transfer
is possible even when the host process has run out of memory. The other three
are allocated for the duration of a transfer. If all four slots are occupied,
or there is no memory for another buffer, the server keeps the control
connection open and replies with
`450 Transfer slot unavailable; retry later.`. Simultaneous reads of the same
path are allowed, but an overlapping operation involving a writer is rejected
with `450 File busy.` before the destination is opened or truncated. Transfer
admission canonicalizes Vita path aliases without changing the path used for
I/O: Unicode case variants, an omitted slash after the device colon, repeated
separators, `.` components, and `..` components clamped at the device root all
share one conflict identity. Case mapping uses a fixed one-to-one Unicode table
rather than the host process locale.

Up to eight clients can be connected. A client that loses its network cannot tell
the server, so when all eight places are taken, the one that has sent no command
for the longest time has to leave, if that is at least 10 seconds. A client that
sends no command for 5 minutes is disconnected as well. A running transfer does
not count as silence.

FTP has no standard mechanism for advertising this active-transfer limit.
Configure FileZilla's simultaneous-transfer, simultaneous-upload, and per-site
connection limits to four when using the full pool capacity. A temporary `450`
may be retried by the client, but it does not cause FileZilla to learn a lower
server limit.

If you want curl to send the full FTP path directly instead of changing
directories first, use the double-slash URL form:
```
curl -q --ftp-method nocwd ftp://IP_TO_VITA:1337//ux0:/somedir/
```

## Command server

Send a command by opening a TCP connection to the port 1338 of your Vita.

For example, you can reboot your vita by running:
```
echo reboot | nc IP_TO_PSVITA 1338
```

Note that you need to append a newline character to the command that you send. `echo` already adds one, which is why it works here.

Multiple commands can be executed sequentially by separating them with
semicolons. The final semicolon is optional:

```
echo 'press cross; wait 100ms; release cross' | nc IP_TO_PSVITA 1338
```

### Available commands

| Command   | Arguments                       | Explanation                  |
| --------- | ------------------------------- | ---------------------------- |
| `config`  | none, `<setting>` or `<setting> <value>` | show or change what is kept across reboots, see [Settings](#settings) |
| `help`    | none                            | display the help screen      |
| `kmod`    | `load`, `unload` or `reload`    | load or unload a kernel plugin without rebooting, see [Plugins](#plugins) |
| `launch`  | `<TITLEID>`                     | launch an application by id e.g. `launch VHBB00001` to launch the [Vita Homebrew Browser](https://github.com/devnoname120/vhbb) |
| `nosleep` | `never`, `plugged`, `battery`, `always` or `status` | when to keep the console awake, see [No-sleep](#no-sleep) |
| `press`   | input target and values         | press a button, position a stick, or start/update a touch |
| `promote` | `<directory>`                   | promote an extracted Vita application directory |
| `quit`    | `<TITLEID>` or `all`            | quit an application by id, or all running applications |
| `reboot`  | none                            | reboot the console           |
| `record`  | `start` or `stop`                | record buttons, sticks, and touch input for replay |
| `release` | input target                    | release one input or all synthetic input |
| `screen`     | `on` or `off`                   | turn the screen on or off. Only the OLED or LCD goes dark: the app goes on running, for example to be shown on a PC. The power button turns it back on too (`panel`, its name before, still works) |
| `screenshot` | none                            | request a native screenshot without simulating buttons |
| `standby`    | none                            | put the console in standby mode, as in the power menu. It cannot be reached before someone wakes it up |
| `syscon`     | `check`, `dump`, `show`, `enable`, `disable` or `restore` | read or change the power settings of Syscon, see [Automatic power-on](#automatic-power-on) |
| `umod`       | `load`, `unload` or `reload`    | load or unload a user plugin without rebooting, see [Plugins](#plugins) |
| `uninstall`  | `<TITLEID>`                     | uninstall an application by id |
| `usb`        | `on`, `off`, `video` or `status` | use the USB cable instead of Wi-Fi, see [docs/usb.md](docs/usb.md) |
| `version`    | none                            | display the loaded Vita Companion module version |
| `wait`    | duration ending in `ms` or `s`  | wait before executing the next chained command |

`wait` accepts integer durations such as `wait 1000ms` and `wait 3s`.

### Settings

`config` lists the settings, `config <setting>` explains the current value, and
`config <setting> <value>` changes it:

| Setting | Values (the first is the default) | Explanation |
| ------- | ------ | ----------- |
| `nosleep` | `always`, `never`, `plugged` or `battery` | when to keep the console awake, see [No-sleep](#no-sleep) |
| `power_button_on_battery` | `standby` or `screen_off` | what the power button does on battery, see [Screen and power button](#screen-and-power-button) |
| `power_button_on_charge` | `screen_off` or `standby` | what it does while the console is plugged in |
| `restart_on_crash` | `off` or `on` | restart the console after a crash or a freeze, see [Automatic power-on](#automatic-power-on) |
| `usb` | `manual` or `auto` | whether to use the USB cable from every boot on, see [docs/usb.md](docs/usb.md) |
| `wifi` | `reconnect` or `system` | whether to connect to the Wi-Fi again when the system has given up. It only tries for a few seconds after a start or a wake-up. `reconnect`, the default, tries again every 10 seconds for as long as it takes, unless the Wi-Fi is turned off, a game uses the ad hoc mode, or the battery is below 20% without a charger. It also undoes a disconnection in the settings of the console |

```
echo 'config nosleep plugged' | nc IP_TO_PSVITA 1338
```

With `vitacompanion_settings.suprx` [installed](#install), they can also be changed
in the Settings app of the console, under VitaCompanion.

They are kept in `ur0:tai/vitacompanion/vitacompanion.cfg`. VitaCompanion creates
this file at boot, with a comment for each setting, and adds the settings that are
missing. It can also be edited by hand, on Windows too, and is read at boot. Lines
that start with `#` are comments:

```
# Stay awake: never, plugged, battery (plugged in, or 20% or more), always
nosleep=plugged
```

`vitacompanion_state.cfg`, next to it, is not for you to edit: VitaCompanion keeps
what it has to remember there.

### No-sleep

By default the console does not go to sleep by itself, so that it stays
reachable. `config nosleep` changes when (`nosleep`, its name before, still works):

| Mode | The console stays awake |
| ---- | ----------------------- |
| `never` or `off` | as if VitaCompanion were not there |
| `plugged` | while it is plugged in |
| `battery` | while it is plugged in, or its battery has 20% or more |
| `always` or `on` | always (the default) |

`standby` puts the console in standby mode in every mode.

### Screen and power button

While the console is plugged in, only the screen turns off: the console is not
locked and the app goes on running.

- The power button turns the screen off, and back on. When the console is unplugged
  meanwhile, it goes to sleep.
- When nothing was pressed or touched for as long as the system waits before it
  locks the console, the screen turns off instead. Any button or touch turns it
  back on, and also reaches the app.

On battery the system does what it always does: it locks the console and stops the
app, and the power button puts the console in standby mode about 15 seconds later,
in every no-sleep mode.

`power_button_on_battery` and `power_button_on_charge` change what the button does:
with `screen_off` it only turns off the screen and the console stays awake, with
`standby` it does what the system does.

Holding the power button still shows the menu to turn off the console.

### Automatic power-on

The console can turn itself back on after a crash, and when a charger is plugged
in. All of it is off by default. The recovery from crashes was tried on a PCH-1000
with 3.65, on battery, and the start with a charger too. What was not tried yet is
listed in [docs/auto-power-on.md](docs/auto-power-on.md#results).

| Command | Effect |
| ------- | ------ |
| `config restart_on_crash on` | restart after a total freeze, stuck threads, stuck storage, or a crash of SceShell or the GPU, on battery too |
| `config restart_on_crash off` | as if VitaCompanion were not there (the default) |
| `config restart_on_crash` | what would happen right now |
| `syscon check` | compare the settings of Syscon with the expected ones. Changes nothing |
| `syscon dump` | send a copy of all its settings. Changes nothing |
| `syscon show` | show what was changed |
| `syscon enable charger` | turn on whenever a charger is plugged in |
| `syscon enable chargehold` | do not wake up to charge on a computer, which could get in the way of `restart_on_crash` |
| `syscon enable alarm` | let `restart_on_crash` also work after a kernel crash |
| `syscon disable ...` | undo one or more of these three |
| `syscon restore` | put the original settings back |

After 3 automatic
starts in a row it pauses until the console has been on for 5 minutes. `reboot` does
not count as one, and starts the count again. A console
that you turn off on battery stays off, and so does one that crashes with less
than 20% of battery and no charger.

Storage counts as stuck when `ux0:` or `ur0:` does not answer for a minute and nothing
is read from it or written to it either. Slow operations, such as making a file much larger, do not
restart the console. To restart a stuck console at once, send `reboot`. A game that
hangs or crashes by itself does not restart the console.

`syscon enable` writes to the flash of Syscon, the chip that handles power, and
stays even without VitaCompanion. It refuses if the settings are not the expected
ones. With `charger`, the console cannot be turned off while a charger is plugged
in: it starts again.

### Plugins

`kmod` is for kernel plugins (`.skprx`) and `umod` for user plugins (`.suprx`):

| Command | Effect |
| ------- | ------ |
| `kmod load <path>` | load and start it |
| `kmod unload <name>` | stop and unload it |
| `kmod reload <name> <path>` | unload it, then load the new file |
| `umod load <path>` | load and start it in SceShell |
| `umod load <path> <TITLEID>` | load and start it in a running app |
| `umod load <path> all` | load and start it in SceShell, in every running app, and in every app that starts later |
| `umod unload <name> [TITLEID]` | stop and unload it wherever it is, or only from an app |
| `umod reload <name> <path> [TITLEID]` | the same, then load the new file where it was |

```
echo 'kmod reload myplugin ur0:tai/myplugin.skprx' | nc IP_TO_PSVITA 1338
```

The name is the one in the `.yml` of the plugin, which may differ from that of
the file. The UID that `load` prints also works. Nothing is written to the
taiHEN configuration: a reboot undoes everything.

A plugin has to release its hooks and end its threads in `module_stop`, or
unloading it can crash the console. It can also refuse to unload, and one that
another program uses is left alone. VitaCompanion cannot unload itself.

The code of a user plugin runs in its app. If the app is suspended it may not
run before the app is resumed: the command gives up waiting after 10 seconds.

### Screenshots

```
echo screenshot | nc IP_TO_PSVITA 1338
```

`screenshot` queues SceShell's native capture on its main thread. It does not
press PS/Home or START, suspend the game, or call the capture callback from the
network thread. The response `Screenshot requested.` acknowledges the request;
encoding and gallery storage happen asynchronously. Normal system screenshot
restrictions still apply. Find the result in Photos or under
`ux0:/picture/SCREENSHOT/` over FTP. Screenshot plugins can change the format or
destination.

The dispatcher is identified from its Thumb instructions and the
`ScreenShotCapture` event name, rather than SDK NIDs or firmware offsets. The
resolver was checked against all 41 available 3.60–3.74 retail, devkit, testkit,
internal/debug, and no-watermark images. An absent or ambiguous match returns
an error without calling a guessed address. This is static compatibility
validation, not a claim of execution on every hardware/firmware combination.

### Input recording

Start recording, perform the inputs on the Vita, then stop and save the response:

```bash
echo 'record start' | nc IP_TO_PSVITA 1338
echo 'record stop' | nc IP_TO_PSVITA 1338 > replay.txt
nc IP_TO_PSVITA 1338 < replay.txt
```

A successful `record stop` returns only a newline-terminated command chain,
with no heading or success message, for example:

```
release all; wait 100ms; press cross; wait 250ms; release cross; wait 50ms; release all;
```

The chain preserves the leading idle time, each input change, and the time
between the last change and stopping. It starts and ends with `release all`
so replay does not leave synthetic controls held. Release real controls before
replaying. Button/stick state is sampled by the kernel every 8 ms; touch
changes are observed in the foreground input process's existing touch-read
hooks before synthetic touches are added. Background readers are excluded so
their filtered empty frames cannot become false releases. Consequently touch
capture follows the application's reads, and
timings have millisecond resolution and are not cycle-accurate. Buffered touch
reads preserve their sample spacing and are merged with control events in
timestamp order. Touch IDs retain stable replay slots when report order changes.
Both sticks and both touch panels are supported.

Recordings are bounded to 1024 input changes and the existing four touch slots
per panel. An overflow or unsupported touch state makes `record stop` return
an explicit error instead of an incomplete replay. Stopping without starting,
or starting twice, also returns an error. The command server accepts up to
64 KiB and 2304 commands per request so a successful recording can be sent back
unchanged. Large request/response and parsing buffers are allocated on the heap.

Recording requires the matching updated `vitacompanion_kernel.skprx` and
`vitacompanion.suprx`; replace both and reboot before using it.

`promote` accepts only an extracted application directory, for example
`promote ux0:data/my-homebrew`. It does not extract or install VPK files. If
the directory does not already contain `sce_sys/package/head.bin`, Vita
Companion generates compatible promotion metadata from `sce_sys/param.sfo`,
including a fallback content ID for homebrew that omits `CONTENT_ID`.

Buttons use the following form:

```
press cross
release cross
```

Supported button names are `select`, `start`, `up`, `right`, `down`, `left`,
`l`, `r`, `l1`, `r1`, `l2`, `r2`, `l3`, `r3`, `triangle`, `circle`, `cross`
(`x` is an alias), `square`, and `ps`. The shoulder buttons of the console are
`l1` and `r1`; `l` and `r` are the same as `l2` and `r2`, which only a pad has
and most apps do not read.

Prefix a button with `p2-` (`press p2-cross`) to press it for a second player.
A handheld Vita has no controller port to emulate for it, so these buttons
reach only apps that ask for them with `vitaCompanionKernelGetPlayer2()`.

Use `left-stick` or `right-stick` as the analog-stick target. Coordinates are
integers from 0 through 255, with 128 as the center:

```
press left-stick 0 128
release left-stick
press right-stick 255 128
release right-stick
```

Front and rear touches have four independently controlled slots, numbered 0
through 3. Repeating `press` for an active slot moves that same touch while
preserving its contact ID. Coordinates use the Vita's raw 1920 by 1088 touch
space:

```
press front-touch 0 960 544
release front-touch 0
press rear-touch 1 400 300
release rear-touch 1
```

Use `release all` to clear every synthetic button, stick, and touch.
 
 **Note**: Commands are defined in [`src/cmd_definitions.c`](https://github.com/robsdedude/vitacompanion/blob/master/src/cmd_definitions.c), you can add new commands there.
 
 # Integration in IDE's
 
 ## VSCode
 
 https://github.com/imcquee/vitacompanion-VSCODE
 
# Acknowledgements 

Thanks to xerpi for his [vita-ftploader](https://bitbucket.org/xerpi/vita-ftploader/src/87ef1d13a8aa/plugin/?at=master) plugin, I stole a lot of his code (with his permission). Thanks to cpasjuste for [PSP2SHELL](https://github.com/Cpasjuste/PSP2SHELL), it inspired me to create this tool.
