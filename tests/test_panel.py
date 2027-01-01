"""Runs kernel/panel.c and kernel/button.c against a fake panel and the system's display timers."""
import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

HARNESS = r"""
#include "button.h"
#include "panel.h"
#include <psp2kern/power.h>
#include <assert.h>
#include <stdint.h>
#include <string.h>

/* The panel, and what the system thinks of it. */
static int level = 80, user_level = 80, busy, switched;
static int system_on = 1, lcd, tv, old_firmware;
static uint64_t now_us = 1000000000;
static uint64_t last_input = 1000000000; /* what resets the timers */
static uint64_t timeout = 60000000;
static int mode = 4, plugged, suspends, locks, woken;
static uint64_t now_checked, now_polled;
typedef void (*button_callback)(uint32_t, uint32_t, void *);
static button_callback callback;

static int panel_on(void) { switched++; return 0; }
static int panel_off(void)
{
    if (busy > 0)
        return --busy, (int)0x803F0A05;
    level = 0;
    return 0;
}
static int panel_get(void) { return level; }
static int panel_set(int value)
{
    if (busy > 0)
        return --busy, (int)0x803F0A05;
    level = value;
    return 0;
}
static int add_callback(uint32_t mask, button_callback function, void *arg,
    uint32_t *buttons)
{
    assert(mask == 0x40000000 && !arg && !buttons);
    callback = function;
    return 2;
}
static int remove_callback(unsigned int index)
{
    assert(index == 2);
    callback = NULL;
    return 0;
}
static uint32_t display_active(void) { return system_on; }
void vitacompanion_input_wake(void) { woken = 1; }
uint64_t ksceKernelGetSystemTimeWide(void) { return now_us; }
int kscePowerIsPowerOnline(void) { return plugged; }
int kscePowerGetPowerSwMode(void) { return mode; }
int kscePowerSetPowerSwMode(int value) { mode = value; return 0; }
int kscePowerRequestSuspend(void) { suspends++; return 0; }
static void display(int on)
{
    if (!on && system_on)
        locks++; /* by the shell, which stops the app too */
    system_on = on;
    level = on ? user_level : 0;
    last_input = now_us;
}
int kscePowerRequestDisplayOff(void) { display(0); return 0; }
int kscePowerGetIdleTimer(unsigned int timer, SceUInt64 *elapsed,
    SceUInt64 *remaining)
{
    assert(timer == 2);
    *elapsed = now_us - last_input;
    *remaining = timeout - *elapsed;
    return 0;
}
int module_get_export_func(int pid, const char *module, uint32_t library,
    uint32_t function, uintptr_t *out)
{
    static const uint32_t nids[2][4] = {
        {0x4C7836C7, 0xBC84602E, 0x43EF811A, 0xF9624C47},
        {0x5F4124AB, 0x1A0A7519, 0x3A6D6AC3, 0x581D3A87}};
    static void *const functions[] = {
        (void *)panel_on, (void *)panel_off, (void *)panel_get,
        (void *)panel_set};
    int i;

    (void)pid; (void)library;
    if (function == 0xFF9D4DD4 && !old_firmware)
        return *out = (uintptr_t)add_callback, 0;
    if (function == 0x4CCB2153)
        return *out = (uintptr_t)remove_callback, 0;
    if (function == 0x394DE492)
        return *out = (uintptr_t)display_active, 0;
    if (tv || strcmp(module, lcd ? "SceLcd" : "SceOled"))
        return -1;
    for (i = 0; i < 4; ++i)
        if (nids[lcd][i] == function)
            return *out = (uintptr_t)functions[i], 0;
    return -1;
}
int ksceKernelPowerTick(int type)
{
    assert(type == 6);
    if (!system_on)
        return 0;
    if (level == 1)
        level = user_level; /* it was dimmed */
    last_input = now_us;
    return 0;
}
static void input(void) { ksceKernelPowerTick(6); }
/* One round of the input thread. */
static int thread(void)
{
    int busy = vitacompanion_button_update(now_us);

    woken = 0;
    busy |= vitacompanion_panel_update();
    if (!vitacompanion_panel_is_off())
        now_checked = now_us;
    else if (now_us - now_checked >= vitacompanion_panel_interval())
    {
        vitacompanion_panel_keep_off();
        now_checked = now_us;
        busy = 1;
    }
    return busy;
}
static void pass(int ms)
{
    for (; ms > 0; ms -= 10)
    {
        now_us += 10000;
        if (timeout && system_on)
        {
            uint64_t idle = now_us - last_input;

            if (idle >= timeout)
                display(0);
            else if (idle >= timeout * 3 / 4 && level)
                level = 1;
        }
        if (now_us - now_polled >= 1000000)
        {
            vitacompanion_panel_idle();
            now_polled = now_us;
        }
        thread();
    }
}
static void seconds(int count) { pass(count * 1000); }
static int update(void)
{
    int rounds = 1;

    while (vitacompanion_panel_update())
        assert(++rounds < 200);
    return rounds;
}
static void turn(int on) { vitacompanion_panel_request(on); update(); }
static void power_button(void)
{
    display(!system_on);
}
/* As ScePower's thread: it looks at the mode when the button comes up. */
static void press(int ms)
{
    int was_on = system_on;

    last_input = now_us;
    if (callback)
        callback(0x40000000, 0, NULL);
    if (!was_on)
        display(1);
    pass(ms);
    last_input = now_us;
    if (callback)
        callback(0, 0x40000000, NULL);
    if (was_on && ms < 2000 && (mode & 4))
        display(0);
    pass(500);
    assert(mode == 4);
}
"""


class PanelTests(unittest.TestCase):
    def run_scenario(self, main):
        with tempfile.TemporaryDirectory() as directory:
            tmp = pathlib.Path(directory)
            kernel = tmp / "psp2kern" / "kernel"
            kernel.mkdir(parents=True)
            (kernel / "suspend.h").write_text(
                "#define SCE_KERNEL_POWER_TICK_DISABLE_OLED_DIMMING 6\n"
                "int ksceKernelPowerTick(int type);\n", encoding="utf-8")
            (kernel / "threadmgr.h").write_text(
                "#include <stdint.h>\n"
                "uint64_t ksceKernelGetSystemTimeWide(void);\n",
                encoding="utf-8")
            (tmp / "psp2kern" / "ctrl.h").write_text(
                "#define SCE_CTRL_POWER 0x40000000\n", encoding="utf-8")
            (tmp / "psp2kern" / "power.h").write_text("""#pragma once
                #include <psp2kern/types.h>
                int kscePowerIsPowerOnline(void);
                int kscePowerGetPowerSwMode(void);
                int kscePowerSetPowerSwMode(int mode);
                int kscePowerRequestSuspend(void);
                int kscePowerRequestDisplayOff(void);
                """, encoding="utf-8")
            (tmp / "psp2kern" / "types.h").write_text(
                "#pragma once\ntypedef int SceUID;\ntypedef unsigned int SceUInt32;\n"
                "typedef unsigned long long SceUInt64;\n", encoding="utf-8")
            (tmp / "taihen.h").write_text(
                "#define KERNEL_PID 0x10005\n", encoding="utf-8")
            (tmp / "test.c").write_text(
                HARNESS + "int main(void)\n{\n" + main + "\nreturn 0;\n}\n",
                encoding="utf-8")
            subprocess.run([os.environ.get("CC", "cc"), "-std=gnu99", "-Wall",
                            "-Wno-unused-function", "-I", str(tmp), "-I",
                            str(ROOT / "include"), "-I",
                            str(ROOT / "kernel"), str(tmp / "test.c"),
                            str(ROOT / "kernel" / "panel.c"),
                            str(ROOT / "kernel" / "button.c"),
                            "-o", str(tmp / "test")], check=True)
            result = subprocess.run([str(tmp / "test")], capture_output=True,
                                    text=True, timeout=30)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_off_and_on(self):
        for lcd in (0, 1):
            self.run_scenario("""
                lcd = %d;
                assert(update() == 1 && level == 80);
                turn(0);
                assert(level == 0 && vitacompanion_panel_is_off());
                turn(0);
                turn(1);
                assert(level == 80 && !vitacompanion_panel_is_off());
                assert(switched == lcd);
                busy = 9; turn(0); assert(level == 0);
                busy = 9; turn(1); assert(level == 80);""" % lcd)

    def test_system_does_not_stop_the_app(self):
        self.run_scenario("""
            turn(0);
            seconds(600);
            assert(system_on && level == 0);
            turn(1);
            assert(level == 80);
            seconds(60);
            assert(!system_on); /* as usual again */""")

    def test_already_dimmed(self):
        self.run_scenario("""
            seconds(50);
            assert(level == 1);
            turn(0);
            assert(level == 0);
            seconds(100);
            turn(1);
            assert(level == 80);""")

    def test_power_button_turns_it_back_on(self):
        self.run_scenario("""
            turn(0); seconds(5);
            power_button(); seconds(5);
            assert(!system_on && level == 0);
            power_button(); seconds(5);
            assert(system_on && level == 80);
            assert(!vitacompanion_panel_is_off());
            turn(0); assert(level == 0);
            turn(1); assert(level == 80);""")

    def test_nothing_to_turn_off(self):
        """It is not turned off later, when it comes back on."""
        self.run_scenario("""
            power_button(); turn(0);
            power_button(); update(); seconds(3); update();
            assert(level == 80 && !vitacompanion_panel_is_off());""")
        self.run_scenario("tv = 1; turn(0); turn(1); assert(level == 80);")

    def test_plugged_button_only_turns_off_the_panel(self):
        for lcd in (0, 1):
            self.run_scenario("""
                lcd = %d; plugged = 1;
                vitacompanion_button_init();
                press(100);
                assert(level == 0 && system_on && !locks);
                seconds(300); /* it stays off, touched or not */
                input(); seconds(2);
                assert(level == 0 && system_on && !locks && !suspends);
                press(100);
                assert(level == 80 && !locks);
                press(100); press(100);
                assert(level == 80 && !locks);
                press(2500); /* the system's menu */
                assert(level == 80 && !locks);
                press(100);
                press(2500); /* has to be seen */
                assert(level == 80 && !locks);
                vitacompanion_button_term();
                assert(!callback && mode == 4);""" % lcd)

    def test_button_on_battery(self):
        self.run_scenario("""
            vitacompanion_button_init();
            press(100);
            assert(level == 0 && !system_on && locks == 1);
            press(100);
            assert(level == 80 && system_on);
            /* After `screen off` it turns it on. */
            turn(0); seconds(2); assert(level == 0);
            press(100);
            assert(level == 80 && system_on && locks == 1);
            vitacompanion_button_only_screen = 3;
            press(100); seconds(100);
            assert(level == 0 && system_on && locks == 1 && !suspends);
            press(100);
            assert(level == 80 && locks == 1);
            vitacompanion_button_only_screen = 1;
            plugged = 1; press(100);
            assert(!system_on && locks == 2);""")

    def test_button_is_left_to_the_system(self):
        for case in ("tv = 1", "old_firmware = 1", "mode = 2"):
            self.run_scenario("""
                %s; plugged = 1;
                vitacompanion_button_init();
                if (mode == 2)
                {
                    callback(0x40000000, 0, NULL); pass(50);
                    assert(mode == 2);
                    callback(0, 0x40000000, NULL); pass(50);
                    assert(mode == 2 && level == 80);
                    return 0;
                }
                press(100);
                assert(level == 0 && !system_on && locks == 1);""" % case)

    def test_unplugged_while_off(self):
        self.run_scenario("""
            plugged = 1;
            vitacompanion_button_init();
            press(100);
            plugged = 0; seconds(3); plugged = 1; seconds(10);
            assert(!suspends); /* the port came back */
            plugged = 0; seconds(7);
            assert(suspends == 1);
            seconds(20);
            assert(suspends == 1);
            press(100); assert(level == 80);
            plugged = 1; turn(0); /* `screen off` */
            plugged = 0; seconds(30);
            assert(suspends == 1 && level == 0 && !locks);""")

    def test_plugged_timeout_only_turns_off_the_panel(self):
        self.run_scenario("""
            plugged = 1;
            vitacompanion_button_init();
            seconds(50); assert(level == 1);
            seconds(9); assert(level == 0 && system_on);
            seconds(600); assert(level == 0 && system_on && !locks);
            input(); pass(300);
            assert(level == 80 && !locks);
            seconds(30); input(); seconds(40); assert(level == 80);
            seconds(20); assert(level == 0 && system_on);
            press(100); assert(level == 80 && !locks);
            seconds(60); assert(level == 0);
            plugged = 0; seconds(7);
            assert(!system_on && locks == 1 && !suspends && level == 0);
            press(100); pass(1500);
            assert(system_on && level == 80);
            seconds(61); /* on battery: as usual */
            assert(!system_on && locks == 2);
            plugged = 1; seconds(200);
            press(100); seconds(5);
            assert(system_on && level == 80);
            timeout = 0; seconds(600);
            assert(level == 80);""")


if __name__ == "__main__":
    unittest.main()
