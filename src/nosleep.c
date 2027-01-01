/*
 * Keeps the console awake by resetting its sleep timer every second.
 *
 * The power button only turns the screen off: what puts the console to sleep
 * is the same timer, 15 seconds later. So leave the timer alone after a press,
 * until the screen is back on.
 */
#include "nosleep.h"

#include "config.h"
#include "log.h"

#include <psp2/kernel/processmgr.h>
#include <psp2/kernel/threadmgr.h>
#include <psp2/power.h>
#include <string.h>

#define CONFIG_KEY "nosleep"
#define MIN_BATTERY_PERCENT 20
#define NOSLEEP_INTERVAL_US (1000 * 1000)

/* VitaSDK has no names for these. */
#define POWER_DISPLAY_OFF 0x00400000u /* set for as long as it is off */
#define POWER_BUTTON_PRESS 0x80000000u

extern volatile int run;

static const char *const names[] = {
    [NOSLEEP_NEVER] = "never",
    [NOSLEEP_PLUGGED] = "plugged",
    [NOSLEEP_BATTERY] = "battery",
    [NOSLEEP_ALWAYS] = "always"
};

static SceUID nosleep_thid = -1;
static volatile nosleep_mode mode = NOSLEEP_ALWAYS;
static volatile bool sleep_requested;

bool nosleep_parse_mode(const char *name, nosleep_mode *value)
{
    unsigned int i;

    if (!strcmp(name, "on"))
        name = names[NOSLEEP_ALWAYS];
    else if (!strcmp(name, "off"))
        name = names[NOSLEEP_NEVER];
    for (i = 0; i < sizeof(names) / sizeof(names[0]); ++i)
    {
        if (!strcmp(name, names[i]))
        {
            *value = (nosleep_mode)i;
            return true;
        }
    }
    return false;
}

const char *nosleep_mode_name(nosleep_mode value)
{
    return names[value];
}

static bool should_stay_awake(void)
{
    int percent;

    if (sleep_requested || mode == NOSLEEP_NEVER)
        return false;
    if (mode == NOSLEEP_ALWAYS || scePowerIsPowerOnline())
        return true;
    if (mode == NOSLEEP_PLUGGED)
        return false;
    /* An error if there is no battery, or it is not known yet. */
    percent = scePowerGetBatteryLifePercent();
    return percent < 0 || percent >= MIN_BATTERY_PERCENT;
}

static int power_callback(int notify_id, int notify_count, int power_info,
    void *common)
{
    (void)notify_id;
    (void)notify_count;
    (void)common;

    if (!((unsigned int)power_info & POWER_DISPLAY_OFF))
        sleep_requested = false;
    else if ((unsigned int)power_info & POWER_BUTTON_PRESS)
        sleep_requested = true;
    return 0;
}

static int nosleep_thread(unsigned int args, void *argp)
{
    SceUID callback = sceKernelCreateCallback("vitacompanion_power", 0,
        power_callback, NULL);

    (void)args;
    (void)argp;

    if (callback >= 0)
    {
        int result = scePowerRegisterCallback(callback);

        LOG("scePowerRegisterCallback: 0x%08X\n", result);
        (void)result;
    }

    while (run)
    {
        if (should_stay_awake())
            sceKernelPowerTick(SCE_KERNEL_POWER_TICK_DISABLE_AUTO_SUSPEND);
        sceKernelDelayThreadCB(NOSLEEP_INTERVAL_US);
    }

    if (callback >= 0)
    {
        scePowerUnregisterCallback(callback);
        sceKernelDeleteCallback(callback);
    }
    sceKernelExitDeleteThread(0);
    return 0;
}

int nosleep_start(void)
{
    char saved[16];
    nosleep_mode saved_mode;
    int result;

    if (nosleep_thid >= 0)
        return -1;

    mode = NOSLEEP_ALWAYS;
    sleep_requested = false;
    if (config_get(CONFIG_KEY, saved, sizeof(saved)) >= 0 &&
        nosleep_parse_mode(saved, &saved_mode))
        mode = saved_mode;

    nosleep_thid = sceKernelCreateThread("vitacompanion_nosleep_thread", nosleep_thread, 0x40, 0x1000, 0, 0, NULL);
    if (nosleep_thid < 0)
    {
        result = nosleep_thid;
        nosleep_thid = -1;
        return result;
    }

    result = sceKernelStartThread(nosleep_thid, 0, NULL);
    if (result < 0)
    {
        sceKernelDeleteThread(nosleep_thid);
        nosleep_thid = -1;
        return result;
    }

    return 0;
}

/* The thread ends once run is 0. */
void nosleep_end(void)
{
    if (nosleep_thid >= 0)
    {
        sceKernelWaitThreadEnd(nosleep_thid, NULL, NULL);
        nosleep_thid = -1;
    }
}

int nosleep_set_mode(nosleep_mode new_mode)
{
    mode = new_mode;
    return config_set(CONFIG_KEY, names[new_mode]);
}

nosleep_mode nosleep_get_mode(void)
{
    return mode;
}
