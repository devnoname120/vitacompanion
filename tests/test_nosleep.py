"""Runs src/nosleep.c against a fake clock, battery, config and power button."""
import os
import pathlib
import subprocess
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]

HEADERS = {
    "psp2/kernel/processmgr.h": """
#define SCE_KERNEL_POWER_TICK_DISABLE_AUTO_SUSPEND 1
int sceKernelPowerTick(int type);
""",
    "psp2/kernel/threadmgr.h": """
typedef int SceUID;
SceUID sceKernelCreateThread(const char *name,
    int (*entry)(unsigned int, void *), int priority, unsigned int stack,
    int attr, int affinity, const void *option);
int sceKernelStartThread(SceUID thread, unsigned int size, void *argument);
int sceKernelDeleteThread(SceUID thread);
int sceKernelWaitThreadEnd(SceUID thread, int *result, unsigned int *timeout);
int sceKernelExitDeleteThread(int result);
int sceKernelDelayThreadCB(unsigned int duration);
SceUID sceKernelCreateCallback(const char *name, unsigned int attr,
    int (*callback)(int, int, int, void *), void *common);
int sceKernelDeleteCallback(SceUID callback);
""",
    "vitacompanion_kernel.h": """
#define VITACOMPANION_BUTTON_ON_BATTERY 1
#define VITACOMPANION_BUTTON_ON_CHARGE 2
int vitaCompanionKernelPollScreen(int button_only_screen);
""",
    "psp2/power.h": """
int scePowerIsPowerOnline(void);
int scePowerGetBatteryLifePercent(void);
int scePowerRegisterCallback(int callback);
int scePowerRequestSuspend(void);
int scePowerUnregisterCallback(int callback);
""",
}

HARNESS = r"""
#include "config.h"
#include "nosleep.h"
#include <assert.h>
#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/threadmgr.h>
#include <stdio.h>
#include <string.h>

#define OFF 0x00400000
#define BUTTON ((int)0x80000000)

volatile int run = 1;
static char saved[16]; /* empty: not in the file */
static const char *button, *charge;
static int suspends, polls, only_screen;
static int disk_full;
static int plugged, percent = 50;
static int (*thread)(unsigned int, void *);
static int (*callback)(int, int, int, void *);
static int registered, ticked, second;
static int step(int second);

int config_get(const char *key, char *value, size_t capacity)
{
    assert(capacity >= sizeof(saved));
    if (!strncmp(key, "power_button_on_", 16))
    {
        const char *set = strcmp(key + 16, "battery") ? charge : button;

        strcpy(value, set ? set : "");
        return set ? 0 : -1;
    }
    assert(!strcmp(key, "nosleep"));
    strcpy(value, saved);
    return saved[0] ? 0 : -1;
}
int config_set(const char *key, const char *value)
{
    assert(!strcmp(key, "nosleep"));
    if (disk_full)
        return -28;
    strcpy(saved, value);
    return 0;
}
int sceKernelPowerTick(int type)
{
    assert(type == SCE_KERNEL_POWER_TICK_DISABLE_AUTO_SUSPEND);
    ticked = 1;
    return 0;
}
SceUID sceKernelCreateThread(const char *name,
    int (*entry)(unsigned int, void *), int priority, unsigned int stack,
    int attr, int affinity, const void *option)
{
    (void)name; (void)priority; (void)stack; (void)attr; (void)affinity;
    (void)option;
    thread = entry;
    return 7;
}
int sceKernelStartThread(SceUID id, unsigned int size, void *argument)
{
    (void)id; (void)size; (void)argument;
    return 0;
}
int sceKernelDeleteThread(SceUID id) { (void)id; return 0; }
int sceKernelWaitThreadEnd(SceUID id, int *result, unsigned int *timeout)
{
    (void)id; (void)result; (void)timeout;
    return 0;
}
int sceKernelExitDeleteThread(int result) { return result; }
SceUID sceKernelCreateCallback(const char *name, unsigned int attr,
    int (*function)(int, int, int, void *), void *common)
{
    (void)name; (void)attr; (void)common;
    callback = function;
    return 9;
}
int sceKernelDeleteCallback(SceUID id) { assert(id == 9); return 0; }
int scePowerRegisterCallback(int id) { registered = id; return 0; }
int scePowerUnregisterCallback(int id)
{
    assert(registered == id);
    registered = 0;
    return 0;
}
int vitaCompanionKernelPollScreen(int value)
{
    polls++;
    only_screen = value;
    return 0;
}
int scePowerIsPowerOnline(void) { return plugged; }
int scePowerRequestSuspend(void) { suspends++; return 0; }
int scePowerGetBatteryLifePercent(void) { return percent; }

/* After every second: whether the sleep timer was reset in it. */
int sceKernelDelayThreadCB(unsigned int duration)
{
    assert(duration == 1000000);
    if (!step(second++))
        run = 0;
    ticked = 0;
    return 0;
}
static void power(int info) { callback(0, 1, info, NULL); }
static void start(void)
{
    assert(nosleep_start() == 0);
    thread(0, NULL);
    nosleep_end();
    assert(!registered);
}
"""


class NosleepTests(unittest.TestCase):
    def run_scenario(self, step, main):
        with tempfile.TemporaryDirectory() as directory:
            tmp = pathlib.Path(directory)
            for name, text in HEADERS.items():
                path = tmp / name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("#pragma once\n" + text, encoding="utf-8")
            (tmp / "test.c").write_text(
                HARNESS + "static int step(int second)\n{\n" + step +
                "\n}\nint main(void)\n{\n" + main + "\nreturn 0;\n}\n",
                encoding="utf-8")
            subprocess.run([os.environ.get("CC", "cc"), "-std=gnu99", "-Wall",
                            "-Wno-unused-function",
                            "-DENABLE_LOGGING=0", "-I", str(tmp), "-I",
                            str(ROOT / "src"), str(tmp / "test.c"),
                            str(ROOT / "src" / "nosleep.c"),
                            "-o", str(tmp / "test")], check=True)
            result = subprocess.run([str(tmp / "test")], capture_output=True,
                                    text=True, timeout=30)
        self.assertEqual(0, result.returncode, result.stdout + result.stderr)

    def test_always_is_the_default(self):
        self.run_scenario("""
            assert(ticked && nosleep_get_mode() == NOSLEEP_ALWAYS);
            percent = 1;
            return second < 3;""", "start();")

    def test_modes(self):
        self.run_scenario("""
            static const struct { nosleep_mode mode; int plugged, percent, awake; }
            cases[] = {
                {NOSLEEP_NEVER, 1, 100, 0}, {NOSLEEP_NEVER, 0, 100, 0},
                {NOSLEEP_PLUGGED, 1, 5, 1}, {NOSLEEP_PLUGGED, 0, 100, 0},
                {NOSLEEP_BATTERY, 1, 5, 1}, {NOSLEEP_BATTERY, 0, 20, 1},
                {NOSLEEP_BATTERY, 0, 19, 0}, {NOSLEEP_BATTERY, 0, -1, 1},
                {NOSLEEP_ALWAYS, 0, 1, 1}};
            int count = sizeof(cases) / sizeof(cases[0]);

            if (second > 0 && ticked != cases[second - 1].awake)
            {
                printf("case %d\\n", second - 1);
                assert(0);
            }
            if (second == count)
                return 0;
            assert(nosleep_set_mode(cases[second].mode) == 0);
            plugged = cases[second].plugged;
            percent = cases[second].percent;
            return 1;""", "start();")

    def test_power_button_lets_it_sleep(self):
        self.run_scenario("""
            switch (second)
            {
            case 0: assert(ticked); power(OFF); return 1; /* the timeout */
            case 1: assert(ticked); power(0); return 1;
            case 2: assert(ticked); power(OFF); power(OFF | BUTTON); return 1;
            case 3: assert(!ticked); power(OFF); return 1; /* still off */
            case 4: assert(!ticked); power(0x1000); return 1; /* back on */
            case 5: assert(ticked); power(BUTTON); return 1;
            case 6: assert(ticked); return 0;
            }
            return 0;""", "start(); assert(second == 7);")

    def test_kernel_knows_what_the_power_button_does(self):
        for battery, charge, expected in (
                ("NULL", "NULL", 2), ('"screen_off"', '"screen_off"', 3),
                ('"standby"', '"standby"', 0), ('"?"', '"?"', 2)):
            self.run_scenario("""
                assert(polls == second + 1 && only_screen == %d);
                return second < 2;""" % expected,
                              "button = %s; charge = %s; start();" %
                              (battery, charge))

    def test_standby(self):
        """After the reply, and once."""
        self.run_scenario("""
            if (second == 1)
                nosleep_request_standby();
            assert(suspends == (second >= 3));
            return second < 6;""", "start();")

    def test_mode_is_saved(self):
        self.run_scenario("return 0;", """
            assert(nosleep_set_mode(NOSLEEP_PLUGGED) == 0);
            assert(!strcmp(saved, "plugged"));
            start();
            assert(nosleep_get_mode() == NOSLEEP_PLUGGED);
            disk_full = 1;
            assert(nosleep_set_mode(NOSLEEP_NEVER) == -28);
            assert(nosleep_get_mode() == NOSLEEP_NEVER);""")

    def test_power_button_setting(self):
        source = (ROOT / "src" / "nosleep.c").read_text()

        self.assertIn('config_set(button_keys[on_charge], only_screen ? "screen_off"', source)

    def test_saved_values(self):
        self.run_scenario("return 0;", """
            static const struct { const char *text; nosleep_mode mode; }
            cases[] = {
                {"battery", NOSLEEP_BATTERY}, {"off", NOSLEEP_NEVER},
                {"on", NOSLEEP_ALWAYS}, {"sometimes", NOSLEEP_ALWAYS},
                {"", NOSLEEP_ALWAYS}};
            unsigned int i;

            for (i = 0; i < sizeof(cases) / sizeof(cases[0]); ++i)
            {
                run = 1;
                strcpy(saved, cases[i].text);
                start();
                assert(nosleep_get_mode() == cases[i].mode);
            }""")


if __name__ == "__main__":
    unittest.main()
