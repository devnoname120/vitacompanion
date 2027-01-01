"""Runs the kernel's input thread against fakes, to see when it sleeps."""
import os
import pathlib
import re
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

HARNESS = r"""
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <vitacompanion_input.h>

#define CTRL_REFRESH_US 8000
#define PANEL_CHECK_US 1000000
#define CTRL_EMULATION_SAMPLES 32
#define USER_BUTTON_MASK 0xFFFF
#define SCE_EVENT_WAITOR 1
#define SCE_EVENT_WAITCLEAR 2

typedef int SceUID;
typedef unsigned int SceUInt;
typedef struct { int active; uint8_t x, y; } analog_state;

static SceUID ctrl_wake_flag = 5;
static volatile int ctrl_thread_running = 1;
static volatile int record_requested, record_poll_state;
static uint32_t button_state;
static analog_state analog_states[2];
volatile int usb_input_lost;

static int woken, step_number, polls, usb_active, usb_connected, losses;
static int panel_work, panel_off, panel_checks;
static uint64_t clock_us;
static uint32_t emulated;
static void next(int slept);

static void state_lock(void) { }
static void state_unlock(void) { }
static void clear_state(void) { button_state = 0; losses++; }
static void reset_ctrl_emulation(void) { }
static void poll_recording(void)
{
    record_poll_state = record_requested == 1;
}
static int vitacompanion_usb_connected(void)
{
    return usb_active && usb_connected;
}
static int vitacompanion_usb_active(void) { return usb_active; }
static void vitacompanion_usb_connection_lost(void) { }
static void vitacompanion_panel_request(int on) { (void)on; }
static int vitacompanion_panel_update(void)
{
    return panel_work > 0 && --panel_work > 0;
}
static unsigned int vitacompanion_panel_interval(void)
{
    return PANEL_CHECK_US;
}
static int button_work;
static int vitacompanion_button_update(uint64_t now)
{
    assert(now == clock_us);
    return button_work > 0 && --button_work > 0;
}
static int vitacompanion_panel_is_off(void) { return panel_off; }
static void vitacompanion_panel_keep_off(void) { panel_checks++; }
static uint64_t ksceKernelGetSystemTimeWide(void) { return clock_us; }
static int ksceCtrlSetButtonEmulation(int port, int slot, uint32_t user,
    uint32_t kernel, int samples)
{
    (void)port; (void)slot; (void)user; (void)samples;
    emulated = kernel;
    return 0;
}
static int ksceCtrlSetAnalogEmulation(int port, int slot, int a, int b, int c,
    int d, int e, int f, int g, int h, int samples)
{
    (void)port; (void)slot; (void)a; (void)b; (void)c; (void)d; (void)e;
    (void)f; (void)g; (void)h; (void)samples;
    return 0;
}
static int ksceKernelSetEventFlag(SceUID flag, unsigned int bits)
{
    assert(flag == ctrl_wake_flag && bits == 1);
    woken = 1;
    return 0;
}
static int ksceKernelWaitEventFlag(SceUID flag, unsigned int bits, int mode,
    unsigned int *out, unsigned int *timeout)
{
    assert(flag == ctrl_wake_flag && bits == 1 && !out);
    assert(mode == (SCE_EVENT_WAITOR | SCE_EVENT_WAITCLEAR));
    assert(!timeout == !panel_off);
    if (timeout && !woken)
    {
        assert(*timeout == PANEL_CHECK_US);
        clock_us += *timeout;
        next(1);
        woken = 0;
        return -1;
    }
    while (!woken)
        next(1);
    woken = 0;
    return 0;
}
static int ksceKernelDelayThread(unsigned int duration)
{
    assert(duration == CTRL_REFRESH_US);
    clock_us += duration;
    polls++;
    next(0);
    return 0;
}
static int ksceKernelExitDeleteThread(int result) { return result; }
"""


def function(source, name):
    return re.search(r"^(?:static )?\w+ %s\([^;{]*\)\n\{.*?^\}" % name, source,
                     re.M | re.S).group(0)


class InputThreadTests(unittest.TestCase):
    def run_scenario(self, steps, end):
        source = (ROOT / "kernel" / "main.c").read_text(encoding="utf-8")
        code = "\n".join((
            HARNESS, function(source, "vitacompanion_input_wake"),
            function(source, "ctrl_thread"),
            "static void next(int slept)\n{\nswitch (step_number++)\n{\n" +
            steps + """
            default:
                ctrl_thread_running = 0;
                vitacompanion_input_wake();
            }
            }
            int main(void)
            {
                ctrl_thread(0, NULL);""" + end + "\nreturn 0;\n}\n"))
        with tempfile.TemporaryDirectory() as directory:
            path = pathlib.Path(directory) / "input.c"
            program = pathlib.Path(directory) / "input"
            path.write_text(code, encoding="utf-8")
            subprocess.run([os.environ.get("CC", "cc"), "-std=gnu99", "-Wall",
                            "-I", str(ROOT / "include"), str(path),
                            "-o", str(program)], check=True)
            result = subprocess.run([str(program)], capture_output=True,
                                    text=True, timeout=30)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_sleeps_until_it_is_needed(self):
        self.run_scenario("case 0: assert(slept); break;",
                          "assert(polls == 0);")

    def test_button(self):
        self.run_scenario("""
            case 0: assert(slept); button_state = 4;
                vitacompanion_input_wake(); break;
            case 1: assert(!slept && emulated == 4); break;
            case 2: assert(!slept); button_state = 0;
                vitacompanion_input_wake(); break;
            /* The press and the release each leave one more round. */
            case 3: assert(slept && emulated == 0); break;""",
                          "assert(polls == 2);")

    def test_press_while_it_goes_to_sleep(self):
        """The wake-up comes before the wait."""
        self.run_scenario("""
            case 0: assert(slept); panel_work = 2;
                vitacompanion_input_wake(); break;
            case 1: assert(!slept); button_state = 1; woken = 1; break;
            case 2: assert(!slept && emulated == 1); button_state = 0; break;
            case 3: assert(slept && emulated == 0); break;""", "")

    def test_stick_recording_and_panel(self):
        self.run_scenario("""
            case 0: assert(slept); analog_states[1].active = 1;
                vitacompanion_input_wake(); break;
            case 1: assert(!slept); analog_states[1].active = 0; break;
            case 2: assert(slept); record_requested = 1;
                vitacompanion_input_wake(); break;
            case 3: assert(!slept && record_poll_state == 1); break;
            case 4: assert(!slept); record_requested = 0; break;
            case 5: assert(slept && record_poll_state == 0); panel_work = 3;
                vitacompanion_input_wake(); break;
            case 6: case 7: assert(!slept); break;
            case 8: assert(slept); break;""", "")

    def test_dark_screen_is_checked_every_second(self):
        self.run_scenario("""
            case 0: assert(slept); clock_us = 9000000; panel_work = 2;
                vitacompanion_input_wake(); break;
            case 1: assert(!slept); panel_off = 1; break;
            /* Not right away, and then once per second. */
            case 2: assert(slept && panel_checks == 0); break;
            case 3: assert(slept && panel_checks == 1); break;
            case 4: assert(slept && panel_checks == 2); panel_off = 0; break;
            case 5: assert(slept && panel_checks == 2); break;""", "")

    def test_usb_is_watched(self):
        self.run_scenario("""
            case 0: assert(slept); usb_active = 1;
                vitacompanion_input_wake(); break;
            case 1: assert(!slept); usb_connected = 1; break;
            case 2: assert(!slept); button_state = 8; break;
            case 3: assert(!slept && emulated == 8); usb_connected = 0; break;
            case 4: assert(!slept && losses == 1 && emulated == 0);
                usb_active = 0; usb_input_lost = 1; break;
            case 5: assert(slept && losses == 2 && !usb_input_lost); break;""",
                          "")


if __name__ == "__main__":
    unittest.main()
