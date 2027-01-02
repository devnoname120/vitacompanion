# Automatic power-on: design and test plan

Goal: a retail Vita that turns itself back on after a power cut and after a
crash, on the bottom USB port and, where possible, on battery.

Status: everything below is implemented and off by default. The crash recovery
works on a PCH-1000 with 3.65 (enso_ex), on battery. See [Results](#results) for
what ran and what did not. Paths are relative to the `psp2` reimplementation,
which is of firmware 3.65.

| Command | What it does |
| --- | --- |
| `syscon check`, `syscon dump` | read only: do this first |
| `syscon show` | which settings are changed, and the old values |
| `syscon enable` or `disable`, then one or more of `charger`, `chargehold`, `alarm` | part A and the wake masks. Writes to Syscon's flash |
| `syscon restore` | puts back the values from before the first change |
| `config restart_on_crash on` or `off` | parts B and C, kept across reboots |
| `config restart_on_crash` | what would happen after a crash right now |

## Verdict

Crash recovery should work on battery. Only "turn on when power comes back"
needs power, by nature.

| Event | Stock | Planned, on battery | Planned, on a charger |
| --- | --- | --- | --- |
| Kernel exception or panic | should reboot by itself, see below | same, or one of the next two rows | same |
| Total freeze (no Syscon traffic) | off after 20 s | then on (part B) | then on (part A) |
| Threads stuck, interrupts alive | stuck forever | reboots (part C) | same |
| Storage stuck, threads fine | stuck forever | reboots (part C) | same |
| Unrecoverable GPU crash | message, then off | reboots (part C) | same |
| Shell crash or hang (30 s) | off | reboots (part C) | same |
| Battery ran out | off, stays off | cannot | on once charged a little (part A) |
| Game crash | error dialog, console stays up | same | same |

**Kernel exceptions** rebooted the PCH-1000 by themselves, in retail mode. But on
a PCH-2000 with 3.65 in development mode, the console stayed stopped until
someone held the power button (`retail-cp/crash.c`). The development mode may be
why. Nothing here relies on that reboot: if only one CPU stops, part C restarts
the console after 60 s. If all of them stop, Syscon cuts the power and part B
turns it on again.

Below about 13% of battery (277 mAh, the default), Syscon refuses to turn on
without a charger. This also applies to the reboot after a kernel crash.

Everything relies on Syscon ("Ernie"), a separate microcontroller that stays
powered while the SoC is off and keeps its settings in its own flash.

## Starting with a flat battery

Syscon compares the battery with the levels at `0xA2` in its settings (`0x7A` on a
console with 3G). Each has a charge and a voltage, and **either one** is enough to
refuse. On the PCH-1000, and by default:

| | Needs more than |
| --- | --- |
| Start without a charger, or on a computer (type 1) | 277 mAh (about 12.5%) and 3.5 V |
| Start with a charger (type 2 or 3) | 92 mAh (about 4%) and 3.3 V |
| Stay on | 92 mAh and 3.3 V, or Syscon cuts the power |

So a lower limit for the start alone does nothing: the third row would turn the
console off again at once. Both would have to go down, and then a boot has to run
from an almost empty battery. If its voltage drops, the power goes out in the
middle of the boot, and with `charger` that repeats without a limit. Nothing here
changes these levels.

Measured on the PCH-1000, with the current that the battery reports once per
second (its average, so short peaks do not show):

| | Battery |
| --- | --- |
| Boot, on battery | 220 to 490 mA out, about 1.8 W at most |
| Boot, on a charging port (type 2), at 57% | 600 to 750 mA **in** |
| Awake on that port, nearly full, idle and with three CPUs busy | 0 mA |

So on such a port a boot needs nothing from the battery, and even leaves most of
the current to charge it. The first 3 s of the boot, a game that uses the GPU, a
computer port (type 1), and an almost empty battery were not measured.

## What the bottom USB port provides

Syscon sorts what is plugged into the port by type:

| Plugged in | Seen as | While off |
| --- | --- | --- |
| Charger | type 2 or 3 | can turn the console on (part A) |
| Computer | type 1 | starts a charge-only mode where plugins do not load |
| Charger it does not recognise | unknown | T4 has to show |

A computer has a second problem. After a freeze, the charge-only mode could
start before the alarm of part B and win. Bit 3 of part A's setting
(`chargeHold`) turns that mode off. The cost: plugging the console into a
computer no longer wakes it from off or sleep to charge.

## Part A: turn on when a charger is there

Settings offset `0x1AA` (16 bits):

- bit 0 (`offWakeUnmask22`), `syscon enable charger`: while off, with a charger
  and enough battery, turn on
- bit 3 (`chargeHold`), `syscon enable chargehold`: no charge-only mode, for use
  with a computer. Separate, because a computer then no longer wakes the console
  to charge it

Sony sets both in the retail store demo mode (IDU), which also shows that they
work on the retail port. We can set them without the rest of demo mode.

With bit 0, a shutdown while on a charger turns into a restart.

## Part B: turn on after a total freeze, on battery

The stock kernel already arms a watchdog in Syscon: 20 s without traffic and it
cuts the power. Syscon also has an alarm that can turn the console on from the
off state, whatever the power source. Combining them:

1. Every 5 s, set the alarm to 30 s from now (command `0x0082`, mode 0).
2. On a freeze the alarm is no longer pushed back. Syscon cuts the power at 20 s,
   and the alarm turns the console on 5 to 10 s later.
3. On a normal shutdown, restart or suspend, put the system's own alarm back, so
   that the console stays off. This is the first step that ScePower announces
   (event `0x20F`), when threads and Syscon still work. Without that event
   handler, part B refuses to start. `ksceRtcGetAlarmTick` gives the alarm, and
   the command above sets it: with `ksceRtcSetAlarmTick`, SceRtc would forget an
   alarm that SceShell sets at the same moment. ScePower's next steps (`0x401`)
   check that it did not change.

Syscon has only one alarm. If the one of the system is due first, it is set for
that time instead, so that it still goes off when it should.

Two obstacles, both solved on paper:

- **The shell shuts down again when the alarm turned the console on** (wake
  factor 1). Hook `kscePowerGetWakeupFactor` and return the power button's factor
  (`0x14`) when the boot was ours. Kernel plugins load before the shell.
- **The alarm is blocked in some sessions**: after a crash reboot, or after
  Syscon lost power. `syscon enable alarm` sets bit 1 of the bytes at `0x118`
  and `0x120` (the wake masks for off and suspend), which unblocks it from the
  next start from off, or the next crash reboot. A plain restart keeps the mask
  of the session before it. A model of the mask over the five ways a session can start shows
  all of them waking with this change.

Only a boot with wake factor 1 gets the first change. The factor of a wake-up from
suspend has one more bit, and is left alone.

**At most 3 automatic starts in a row**, or a boot loop would drain the battery.
A start with the power button or after the `reboot` command sets the count back to
0, and every other one counts, also a restart from the power menu. At the third,
parts B and C are paused, until the console has been on for 5 minutes. If the
count cannot be saved, they are paused as well.

A crash before SceShell has started is not counted, and does not start the console
again either: SceRtc clears Syscon's alarm at every boot, before plugins load.

**Never with a low battery.** Below 20% and without a charger, the alarm is taken
away and a dead shell turns the console off as usual, so that restarts cannot
empty the battery. Syscon has a limit of its own, about 13%, which it checks at
every start from off. Stuck threads still restart the console: left alone, it
would stay on until the battery is empty.

Holding the power button to force the console off also triggers the alarm, so it
turns on again once: shut down normally instead. A freeze during the shutdown
itself is not covered, because the alarm is already gone.

## Part C: cases that do not freeze completely

**GPU and shell crashes.** Both end with SceAppMgr asking for a power-off once
the shell is gone. It is that module's only call to `kscePowerRequestStandby`.
The import is hooked, and calls `kscePowerRequestColdReset` instead.

**Threads stuck.** The watchdog restarts on *any* Syscon traffic, and the
controller and touch drivers send some from the vblank interrupt. So it never
fires while interrupts work. In the kernel plugin:

1. One kernel thread per CPU increments a counter every 10 s. They have the
   priority of ScePower's own thread: when they cannot run, the power button does
   not work either. A busy game is far below.
2. Each of them, and a kernel timer whose handler runs in an interrupt, checks
   all four counters.
3. If one has not moved for 60 s, send Syscon a cold reset (command `0x0801`, no
   data, with `ksceSysconCmdExecAsync`, which works in an interrupt).
4. If the console is still there 30 s later, call `ksceKernelPanic()`.

The order of the last two comes from real runs of `retail-cp` on a PCH-2000: the
raw command came back about 25 times out of 25. `ksceSysconSetPowerMode` can hang
for good if ScePower is already shutting down, and a kernel crash may not reboot.

**Storage stuck.** On 2027-01-02 a console stopped answering while a game was
running: every FTP transfer and the save of `reboot` waited for good, the game's
own logs had stopped, and turning it off from the menu froze the screen. The CPUs
were fine, so nothing noticed. What blocked the storage is not known.

A fifth counter, of a thread that opens `ux0:/` and then `ur0:/` every 10 s and reads
one entry, goes through the same checks. Every operation of exFAT takes the lock of its
volume, so this waits for one that is stuck. It reads rather than writes: a write
would wear the flash, and the reset could come in the middle of it. An error does
not count, as there may be no memory card. With a low battery the console is left
as it is.

Waiting for a minute is not enough to tell. To make a file larger, exFAT writes zeros
up to the new size and keeps the lock all along. That took 29 s for 256 MiB, so a
healthy console would be reset in the middle of writing about 530 MiB. But it keeps
finishing writes, and a stuck one does not. So two hooks count those that succeed, and
each one counts like a folder that was read: `sceVopPread` and `sceVopPwrite` as
SceExfatfs imports them, which is all that it uses to read and write a device, USB
included.

Only those of the same device count: SceShell writes to another volume every few
seconds, also while `ux0:` is stuck. The first entry of a root folder always comes from
the device, so the hooks see which one the thread uses for each volume. While that is
not known, or if the hooks cannot be set, the limit is 10 minutes. `reboot` works at
once, also while the storage is stuck.

The checks are paused from the start of a suspend until the console is back. A
timer that missed hours catches up with many calls in a row, so calls that are
too close together do not count.

## Next to retail-cp

`retail-cp` (from `vita-devkit-tools`) hooks the same import of SceAppMgr. If it is
loaded, part C only watches the threads and leaves the shell to it. Its record of
a kernel crash and its switches are in Syscon's scratchpad, at `0x40`-`0xDF` and
`0xE0`-`0xFF`: nothing here uses the scratchpad.

In development mode (switch `0x9F`), ScePower's cold reset and suspend can leave
the console off. So after a shell crash in that mode, the file systems are synced
and the raw reset is used.

## Writing the settings

`kernel/syscon.c` is the only place that writes, and only for a `syscon` command.
The module has no function that takes an offset or a value: a caller picks among
the four bits. Before a write it checks the model, the watchdog, and every value
of R2 and R3 apart from these four bits, and refuses if one differs.

With `ksceSysconCmdExec` (`length` is the data size plus one). Example for
`0x1AA`:

| Step | Command | Data |
| --- | --- | --- |
| Read | `0x1380` | `AA 01 02` |
| Open | `0x1382` | none |
| Write | `0x1381` | `AA 01 02 lo hi` (old value with the new bits) |
| Commit | `0x1384` | none |
| Close | `0x1383` | none |
| Read back | `0x1380` | `AA 01 02` |

The read returns the committed bank, so the read-back proves the write. All
changes of a command are in one commit. There is none if nothing changes, or if a
step before it failed.

The old values are saved as `syscon_backup` in
`ur0:tai/vitacompanion/vitacompanion_state.cfg` before the first write, and no write
happens without that. Each command also prints them. `syscon restore` refuses values from another model.

## PS TV

It has no battery and ignores part A. It has its own bit, offset `0x12` bit 5
(`coldStartOn`), to turn on when mains power returns. Part B was not checked for
it, so `restart_on_crash` only turns on part C there, and `syscon enable` refuses.

## Results

On 2027-01-01, on a PCH-1000 (board `0x00406000`, Syscon `0x0100060D`) with 3.65
and enso_ex, without `retail-cp`. The times start at the crash, and include about
18 s of boot.

| # | Result |
| --- | --- |
| R1 to R4 | all as expected. Of R5, a wall charger reads as `0x3D0` (type 3), a hub on a computer as `0x2D0` (type 2, so a charger as well), and the battery as `0x40` |
| S2 | with `config restart_on_crash on`: rebooted by itself, factor `0x17`, back after about 20 s |
| B3 | on battery, with `config restart_on_crash on`: turned off from the power menu, stayed off |
| B4 | on battery: back after 41 s, factor `0x01`, one more watchdog power-off, and SceShell left it on (so B2 as well) |
| B5 | on battery, after `syscon enable charger alarm`: back after 44 s, factor `0x01`. It was not tried without the setting |
| C1 | on battery: back after 85 s, factor `0x04` |
| C2 | on battery: back after 24 s, factor `0x04` |
| C3 | on battery: the GPU crash screen and its dump, which took over a minute, then a restart, factor `0x04` |
| C6 | on 2027-01-02, on a charger: reset about 67 s after the block began, back 14 s later. With the setting off, FTP hung until the block ended. `reboot` during the block: back after 45 s |
| C7 | the slowest time to open `ux0:/` was 4.4 s, with three large transfers and many small files at once, and 0.2 s without them. `ur0:/` took 0.2 s at most. Making a file of 5 bytes 256 MiB large blocked `ux0:` for 28.9 s. A complete installation was not tried |
| C8 | with 768 MiB: `ux0:` was blocked for 92 s, and the console did not restart. The upload itself then failed |
| T1, T2, T4 | with the wall charger and the hub: turns on when plugged in, and again after a shutdown while plugged in |
| T3 | asleep for 4 minutes on the hub with the `standby` command, and woken up with the power button: no restart |
| B6 | on battery, with the power button and `nosleep=always`: off the network about 30 s later, and resumed when woken up. Not tried with an alarm of the system |
| T5 | freeze while plugged into the hub: back after 46 s, factor `0x16`: part A was first. `chargehold` was not needed. A computer without the hub was not tried |
| Limit | after 3 restarts in a row (with a build where `reboot` still counted), `config restart_on_crash` says "Paused" and everything is off. On again by itself after 5 minutes. With the current build, `reboot` keeps the count at 0 |
| Write | 3 bytes of `0x3F0` changed, one bit each, and nothing else |

**Not run yet:** S1, S3, S4, B1, the alarm of B6, B7 with real freezes, B8, C4, T6, T7, and
the low-battery rule.

## Test plan

Build the test modules apart, and copy them over FTP:

```bash
cmake -S tests/device -B build/device && cmake --build build/device
```

```bash
for t in fault freeze stuck alarm block latency; do curl -q -T build/device/vctest_$t.skprx ftp://IP_TO_VITA:1337/ux0:/data/; done
```

```bash
curl -q -T build/device/vctest_shell.suprx ftp://IP_TO_VITA:1337/ux0:/data/
```

| Test | Command | 5 s later |
| --- | --- | --- |
| fault | `kmod load ux0:data/vctest_fault.skprx` | reads address 0 in the kernel |
| freeze | `kmod load ux0:data/vctest_freeze.skprx` | interrupts off on all 4 CPUs |
| stuck | `kmod load ux0:data/vctest_stuck.skprx` | top-priority threads that never end, interrupts on |
| shell | `umod load ux0:data/vctest_shell.suprx` | SceShell crashes |
| GPU | `promote ux0:data/vctest_gpu`, then `launch VCTG00001` | the GPU crashes |
| block | 1 MiB of anything as `ux0:data/vctest_block.bin`, then `kmod load ux0:data/vctest_block.skprx` | no access to the memory card ends, for 100 s |
| latency | `kmod load ux0:data/vctest_latency.skprx` | nothing: the slowest time to open the folders is in `ux0:data/vctest_latency.txt` |
| alarm | `kmod load ux0:data/vctest_alarm.skprx` | nothing: the next shutdown sets the alarm 60 s ahead |

The GPU test is an app that needs its own build of vitaGL, see
`tests/device/gpu/CMakeLists.txt`. Unpack its `.vpk` to `ux0:data/vctest_gpu`.

Send a command with `echo '...' | nc IP_TO_VITA 1338`. A reboot removes the
modules. Delete the files at the end.

Do the tests without `retail-cp` and out of development mode first: both change
what happens after a crash.

After each boot, run `syscon check` and write down the wake factor ("Last
power-on") and the watchdog power-offs. Wait for 5 minutes of uptime between
tests, or start with the power button, so that the limit of 3 does not interfere.

### R. Read only

`syscon check` does R2 to R5, and ends with `STOP` if something is not as
expected. Run it three times for R5: on battery, on the charger, and on a
computer. `syscon dump` is R1: it sends the settings back and writes nothing on
the console.

```
echo 'syscon dump' | nc IP_TO_VITA 1338 > syscon-settings.txt
echo 'syscon check' | nc IP_TO_VITA 1338
```

| # | Do | Expect |
| --- | --- | --- |
| R1 | Dump settings `0x000`-`0x3EF` to a file | the backup |
| R2 | Check the layout in the dump | `0xD6` = `0x0FA0`. `0x118` = `0x07121E00` (PCH-1000) or `0x0B121E00` (PCH-2000). `0x120` = `0x001C0201` |
| R3 | Read `0x1A8` and `0x1AA` | both 0 |
| R4 | Read the watchdog (command `0x0013`) | `0x0014`: 20 s, mode 0 |
| R5 | Read the power status (command `0x0800`) on battery, on your charger and on a computer | bits 8-9: charger 2 or 3, computer 1 |

**Stop if R2 or R3 differ**: the layout may not be the one studied. Look at the
dump before any write.

### S. Stock behaviour, before any write

With `config restart_on_crash off`, the default.

| # | Do | Expect |
| --- | --- | --- |
| S1 | Shut down on a charger | stays off |
| S2 | `fault`, on battery | reboots, factor `0x17`. **If it stays stopped for 2 minutes**, hold power, and note it: kernel exceptions then need part B or C |
| S3 | `freeze` | off after about 20 s, stays off, counter `0x18` +1 |
| S4 | `stuck` | stuck past 60 s. Hold power to recover |

These cut the power without a clean shutdown: close all apps and sync first.

### B. On battery

`config restart_on_crash on` from B2 on. `syscon enable alarm` only before B5.

| # | Do | Expect |
| --- | --- | --- |
| B1 | `config restart_on_crash off`, `alarm`, shut down | on after 60 s, factor 1, then off again (the shell) |
| B2 | `config restart_on_crash on`, `alarm`, shut down | on after 60 s, and stays on |
| B3 | Shut down normally, wait 2 minutes. Same with `reboot` and `standby` | stays off, restarts once, sleeps |
| B4 | Repeat S3 | off at 20 s, on at about 30 s |
| B5 | `syscon enable alarm`, S2, then S3 in the next session | on again: proves the mask change |
| B6 | Suspend 10 min, and with an alarm of the system set | sleeps, the system's alarm still works |
| B7 | Repeat S3 within 5 minutes of each start, 4 times | 3 restarts, then stays off. `config restart_on_crash` says "Paused" after the third |
| B8 | Repeat S3 below 10% of battery | stays off |

### C. Supervisor and hooks, on battery

With `config restart_on_crash on`.

| # | Do | Expect |
| --- | --- | --- |
| C1 | Repeat S4 | restarts after 60 to 80 s, factor `0x04` |
| C2 | `shell`. Once with `config restart_on_crash off` to compare | restarts instead of turning off |
| C3 | `GPU` | message, then restarts |
| C4 | 2 h of a heavy game, a large FTP transfer, 20 suspends, one of them overnight | no false trigger |
| C5 | S2 again, if the console stayed stopped there | restarts after about 30 s if all CPUs stopped, and 60 to 80 s otherwise |

| C6 | `block`. Once with `config restart_on_crash off` to compare | restarts after 60 to 80 s. Without: FTP hangs for 100 s |
| C7 | `latency`, then large transfers and an installation | far below 60 s |
| C8 | Make a small file 768 MiB large, which blocks `ux0:` for about 90 s | no restart |

### T. On the bottom USB port

| # | Do | Expect |
| --- | --- | --- |
| T1 | `syscon enable charger`, shut down on a charger | on again within about 10 s, factor `0x16` |
| T2 | Shut down unplugged, wait 1 min, plug the charger in | off, then on |
| T3 | Suspend on a charger, 10 min | stays suspended |
| T4 | T2 with each charger and cable you plan to use | on. If not, check R5 |
| T5 | `config restart_on_crash on`, repeat S3 on a computer. Then with `syscon enable chargehold` | with it: always a normal boot |
| T6 | Run the battery flat, wait, plug the charger in | may show the low battery icon and restart a few times, then boots |
| T7 | `syscon restore`, `syscon show`, repeat S1 | the old values, stays off |

## Risks

- **Boot loop.** A plugin that crashes at boot can restart the console 3 times. With
  `charger` and a charger plugged in there is no limit, because Syscon does it.
  Hold L while turning on to skip plugins; unplug the charger first if it restarts
  too fast.
- **A restart that nobody wanted.** If part C is wrong about stuck threads, it
  resets a working console without a clean shutdown. C4 is there for that.
- **Safe mode** has to be entered with the charger unplugged.
- **Flash write.** There are two checksummed banks and a commit writes only the
  unused one, so a power loss during the write should leave the old settings
  valid. Still, charge the battery first.
- **File systems.** A watchdog power-off is a hard cut, and so is the raw reset.

## Evidence

| Claim | Where |
| --- | --- |
| Bit 0 + charger + battery OK: turn on | `NGP/ernie/app/charge.c`, `chargeUpdate` |
| Bit 0 applies to off, not to suspend | `NGP/ernie/app/state.c`, `stateOffHandle` |
| Sony's demo script writes `01 00 0D 00` at `0x1A8` | `sys/internal/driver/src/syscon/syscon.c`, `s_sysconIduModeSetScript` |
| USB types, charger and computer | `NGP/ernie/app/charge.c`, `chargeExternalPower`, `chargeUsbIs1` |
| The alarm turns on from off, without a charger | `NGP/ernie/app/task2.c`, `task2Tick` |
| Mode 0 alarms survive the power-off | `NGP/ernie/app/task2.c`, `task2Off` |
| The shell shuts down after an alarm boot | `vsh/app/shell/startup.cpp`, `shellStartupInit` |
| A crash reboot blocks the alarm | `sys/internal/secure/driver_tzs/power_tzs.c`, `NGP/ernie/app/command.c` (`0x00c0`) |
| Plain writes need no signature or digest | `NGP/ernie/app/configreq.c`, command `0x1381` |
| The stock kernel arms the watchdog at 20 s | `sys/internal/driver/src/power/power_switch.c`, `powerInitializeSwitchHardware` |
| The alarm is cleared at every boot, before plugins | `sys/internal/driver/src/rtc/rtc.c`, `rtcInitWork` |
| Any Syscon frame restarts it | `NGP/ernie/app/host.c`, `hostFrameCommand` |
| Exceptions and panics reboot | `sys/internal/kernel/src/sysmem/debug_dump.c`, `sys/internal/secure/driver_tzs/crashdump_tzs.c` |
| `ksceSysconCmdExec` refuses interrupts, the async one does not | `sys/internal/driver/src/syscon/syscon.c`, `sysconSubmitSynchronousPacket` |
| A cold reset keeps the wake mask of the session | `NGP/ernie/app/state.c`, `stateResetHandle` |
| A timer runs in an interrupt, and again after the delay that it returns | `sys/internal/kernel/src/threadmgr/timer.c`, `timerIntrHandler` |
| The steps of a suspend, a shutdown and a restart | `sys/internal/driver/src/power/power_switch.c`, `powerSwitchTransition` |
| A kernel crash stopped a console for good, the raw reset did not fail | `retail-cp/crash.c`, `words.c` and `power.c` in `vita-devkit-tools`: real runs on a PCH-2000, 3.65, in development mode |
| One lock per exFAT volume, also for opening a folder | `sys/internal/kernel/src/exfatfs/vfs_exfatfs.c`, `_lock_drive_information` |
| GPU and shell crashes end in power-off | `sys/internal/kernel/src/appmgr/appmgr_aborthandler.c`, `appmgr_process.c` |

How sure each part is:

- **`0x1AA`: high.** The four demo scripts carry SHA-1 digests, and all four match
  the decoded bytes, so the offset comes from Sony's own data.
- **`0x118` and `0x120`: medium to high.** Hand sum of the structure, in agreement
  with two offsets noted in the source. R2 checks them before any write.
- **Part B: medium.** Every step is in the code, but the stock system never uses
  an alarm from the off state, so B1 and B2 come first.
- **Timings and battery levels: medium.** Read from code and defaults.
- **GPU hangs: medium.** The one of C3 reaches the handler. Others may freeze the
  bus first. Those should end in the total freeze case.

After a firmware update that changes Syscon's layout, `0x1AA` is kept but the
wake masks go back to their defaults: `config restart_on_crash` says so.

**Other firmwares.** On 2027-01-02, everything that the plugins import, look up or
hook was looked up in the decrypted modules of 38 builds: retail 3.60 to 3.74, devkit,
testkit, internal builds and the 4.00 debug one. All of it is there, and no offset in a
system module is used. ScePower, with the numbers of the power events, is the same in
all of them but for 5 bytes. It only ran on 3.65, though. If the hook of SceAppMgr or
SceVshBridge cannot be installed, `config restart_on_crash` says so and changes
nothing. There is no known function to cancel a kernel timer on 3.60, so the timer ends
by itself.

The reimplementation is itself reverse engineered and was not compared with the
original binaries here.
