/*
 * `config restart_on_crash`: turns the console back on after a crash. The kernel
 * module does it, see kernel/recover.c and docs/auto-power-on.md.
 *
 * A plugin that crashes at every boot would restart the console until the
 * battery is empty. So starts that nobody asked for are counted, and after
 * MAX_STARTS in a row the next crash is left alone. A start with the power
 * button, the `reboot` command, or SETTLED_SECONDS without a crash, resets the
 * count.
 */
#include "recover.h"

#include "cmd_definitions.h"
#include "command_limits.h"
#include "config.h"
#include "log.h"

#include <psp2/io/fcntl.h>
#include <psp2/kernel/threadmgr.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <vitacompanion_kernel.h>
#include <vitacompanion_syscon.h>

#define CONFIG_KEY "restart_on_crash"
#define STARTS_KEY "restart_on_crash_count"
#define REBOOT_EXPECTED "reboot" /* instead of the count */
#define MAX_STARTS 3
#define SETTLED_SECONDS (5 * 60)

/* The low byte of the wake factor. */
#define FACTOR_ALARM 0x01
#define FACTOR_POWER_BUTTON 0x14

extern volatile int run;

static volatile bool enabled;
static volatile int starts;
static SceUID settle_thid = -1;

bool recover_is_enabled(void)
{
    return enabled;
}

static int save_text(const char *text)
{
    int result = state_set(STARTS_KEY, text);

    /* Now: the next crash may come before the system does it by itself. */
    if (result >= 0)
        sceIoSync("ur0:", 0);
    return result;
}

static int save_starts(int value)
{
    char text[] = {(char)('0' + value), '\0'};
    int result = save_text(text);

    if (result >= 0)
        starts = value;
    return result;
}

void recover_expect_reboot(void)
{
    if (enabled)
        save_text(REBOOT_EXPECTED);
}

static int apply(unsigned int extra)
{
    unsigned int flags = enabled && starts < MAX_STARTS ?
        VITACOMPANION_RECOVER_FREEZE | VITACOMPANION_RECOVER_CRASH : 0;
    int result = vitaCompanionKernelRecoverSet(flags | extra);

    /* A PS TV only gets the part that does not need the alarm. */
    return result == VITACOMPANION_RECOVER_ERROR_MODEL ? 0 : result;
}

static int settle_thread(unsigned int args, void *argp)
{
    int seconds;

    (void)args;
    (void)argp;
    for (seconds = 0; run && seconds < SETTLED_SECONDS; ++seconds)
        sceKernelDelayThread(1000 * 1000);
    if (run && save_starts(0) >= 0)
        apply(0);
    return sceKernelExitDeleteThread(0);
}

/* Returns what the kernel needs to know about this start. */
static unsigned int count_start(void)
{
    uint8_t factor[VITACOMPANION_SYSCON_MAX_READ] = {0};
    char saved[sizeof(REBOOT_EXPECTED)];
    bool expected = false;
    int next;
    int result;

    /* Not a count that was written here: do not trust it. */
    starts = 0;
    result = state_get(STARTS_KEY, saved, sizeof(saved));
    if (result >= 0 && !strcmp(saved, REBOOT_EXPECTED))
        expected = true;
    else if (result >= 0)
        starts = saved[0] >= '0' && saved[0] <= '0' + MAX_STARTS && !saved[1] ?
            saved[0] - '0' : MAX_STARTS;
    /* The plugin was loaded again: this start is already counted. */
    if (vitaCompanionKernelRecoverState() & VITACOMPANION_RECOVER_STARTED)
        return 0;

    result = vitaCompanionKernelSysconRead(VITACOMPANION_SYSCON_WAKE_FACTOR, 0,
        factor, sizeof(factor));
    next = starts < MAX_STARTS ? starts + 1 : MAX_STARTS;
    if (expected || (result >= 1 && factor[0] == FACTOR_POWER_BUTTON))
        next = 0;
    /* A count that cannot be saved would never stop a loop. */
    if ((expected || next != starts) && save_starts(next) < 0)
        starts = MAX_STARTS;
    return result >= 1 && factor[0] == FACTOR_ALARM ?
        VITACOMPANION_RECOVER_KEEP_ON : 0;
}

int recover_start(void)
{
    char saved[16];
    unsigned int extra;
    int result;

    settle_thid = -1;
    enabled = false;
    starts = 0;
    if (config_get(CONFIG_KEY, saved, sizeof(saved)) < 0 ||
        strcmp(saved, "on"))
        return 0;
    if (vitaCompanionKernelGetApiVersion() != VITACOMPANION_KERNEL_ABI_VERSION)
        return -1;

    enabled = true;
    extra = count_start();
    result = apply(extra);
    if (starts > 0)
    {
        settle_thid = sceKernelCreateThread("vitacompanion_recover_thread",
            settle_thread, 0x40, 0x1000, 0, 0, NULL);
        if (settle_thid >= 0 &&
            sceKernelStartThread(settle_thid, 0, NULL) < 0)
        {
            sceKernelDeleteThread(settle_thid);
            settle_thid = -1;
        }
    }
    return result;
}

/* The thread ends once run is 0. What the kernel does goes on. */
void recover_end(void)
{
    if (settle_thid >= 0)
        sceKernelWaitThreadEnd(settle_thid, NULL, NULL);
    settle_thid = -1;
}

/* Not with strcpy: GCC makes it stpcpy, which is not there. */
static void append(char *out, const char *text)
{
    memcpy(out + strlen(out), text, strlen(text) + 1);
}

static void report(char *out)
{
    unsigned int state = (unsigned int)vitaCompanionKernelRecoverState();
    vitacompanion_syscon_change change;

    append(out, enabled ? "Restart after a crash: on\n" :
        "Restart after a crash: off\n");
    if (enabled && starts >= MAX_STARTS)
        append(out, "Paused after 3 starts in a row, until the console has been on for 5 minutes.\n");

    append(out, "Total freeze: ");
    if (!(state & VITACOMPANION_RECOVER_FREEZE))
        append(out, "the console turns off\n");
    else if (state & VITACOMPANION_RECOVER_LOW_BATTERY)
        append(out, "the console stays off, the battery is below 20%\n");
    else if (state & VITACOMPANION_RECOVER_ALARM_FAILED)
        append(out, "Error: the alarm cannot be set\n");
    else
        append(out, "the console turns on again\n");

    append(out, "Stuck threads: ");
    if (!(state & VITACOMPANION_RECOVER_CRASH))
        append(out, "the console stays stuck\n");
    else if (state & VITACOMPANION_RECOVER_TIMER_FAILED)
        append(out, "the console restarts, unless all CPUs are stuck\n");
    else
        append(out, "the console restarts\n");

    append(out, "Stuck storage: ");
    if (!(state & VITACOMPANION_RECOVER_STORAGE))
        append(out, "the console stays stuck\n");
    else if (state & VITACOMPANION_RECOVER_LOW_BATTERY)
        append(out, "the console stays stuck, the battery is below 20%\n");
    else
        append(out, "the console restarts\n");

    append(out, "SceShell crash: ");
    if (state & VITACOMPANION_RECOVER_RETAIL_CP)
        append(out, "left to retail-cp\n");
    else if ((state & VITACOMPANION_RECOVER_SHELL) &&
        !(state & VITACOMPANION_RECOVER_LOW_BATTERY))
        append(out, "the console restarts\n");
    else
        append(out, "the console turns off\n");

    if ((state & VITACOMPANION_RECOVER_FREEZE) &&
        vitaCompanionKernelSysconChange(0, 0, &change) >= 0 &&
        !(change.before.wake_mask_off & change.before.wake_mask_suspend &
            SYSCON_WAKE_MASK_ALARM))
        append(out, "The alarm is blocked in some sessions: see `syscon enable alarm`.\n");
}

void cmd_recover(char **arg_list, size_t arg_count, char *res_msg)
{
    const char *value = arg_list[1];
    bool previous = enabled;
    int result;

    (void)arg_count;
    res_msg[0] = '\0';
    if (vitaCompanionKernelGetApiVersion() != VITACOMPANION_KERNEL_ABI_VERSION)
    {
        strcpy(res_msg, "Error: The kernel module is another version. Update both and reboot.\n");
        return;
    }
    if (!strcmp(value, "status"))
    {
        report(res_msg);
        return;
    }
    if (strcmp(value, "on") && strcmp(value, "off"))
    {
        strcpy(res_msg, "Error: value should be 'off' or 'on'\n");
        return;
    }

    enabled = !strcmp(value, "on");
    starts = 0;
    result = apply(0);
    if (result < 0)
    {
        enabled = previous;
        apply(0);
        snprintf(res_msg, CMD_RESPONSE_MAX, "Error: Could not change it (0x%08X).\n",
            (unsigned int)result);
        return;
    }
    result = save_starts(0);
    if (result >= 0)
        result = config_set(CONFIG_KEY, value);
    if (result < 0)
        snprintf(res_msg, CMD_RESPONSE_MAX,
            "Error: Could not save it for the next boots (0x%08X).\n", (unsigned int)result);
    report(res_msg);
}
