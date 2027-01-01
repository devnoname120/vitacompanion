"""Runs kernel/panel.c against a fake panel and the system's display timers."""
import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

HARNESS = r"""
#include "panel.h"
#include <assert.h>
#include <stdint.h>
#include <string.h>

/* The panel, and what the system thinks of it. */
static int level = 80, user_level = 80, busy, switched;
static int idle, system_on = 1, lcd, tv;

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
    if (idle >= 45)
        level = user_level; /* it was dimmed */
    idle = 0;
    return 0;
}
/* One second passes. */
static void second(void)
{
    if (system_on && ++idle == 45 && level)
        level = 1;
    if (system_on && idle == 60)
        system_on = level = 0; /* and the shell stops the app */
    if (vitacompanion_panel_is_off())
        vitacompanion_panel_keep_off();
}
static void seconds(int count) { while (count-- > 0) second(); }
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
    system_on = !system_on;
    level = system_on ? user_level : 0;
    idle = 0;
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
            (tmp / "psp2kern" / "types.h").write_text(
                "typedef int SceUID;\n", encoding="utf-8")
            (tmp / "taihen.h").write_text(
                "#define KERNEL_PID 0x10005\n", encoding="utf-8")
            (tmp / "test.c").write_text(
                HARNESS + "int main(void)\n{\n" + main + "\nreturn 0;\n}\n",
                encoding="utf-8")
            subprocess.run([os.environ.get("CC", "cc"), "-std=gnu99", "-Wall",
                            "-Wno-unused-function", "-I", str(tmp), "-I",
                            str(ROOT / "kernel"), str(tmp / "test.c"),
                            str(ROOT / "kernel" / "panel.c"),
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


if __name__ == "__main__":
    unittest.main()
