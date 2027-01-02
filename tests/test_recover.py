import unittest

from test_command_features import ROOT, compile_and_run


CHECK = r"""
    #define CHECK(condition) \
        do { \
            if (!(condition)) { \
                fprintf(stderr, "line %d: %s\n", __LINE__, #condition); \
                return 1; \
            } \
        } while (0)
"""

FAKE_KERNEL = r"""
    #pragma once
    #include <stddef.h>
    #include <stdint.h>
    #include <stdlib.h>

    typedef int SceUID;
    typedef unsigned int SceSize;
    typedef unsigned int SceUInt;
    typedef unsigned int SceUInt32;
    typedef struct { uint64_t tick; } SceRtcTick;
    typedef struct {
        uint32_t fileHash, lineHash, funcHash;
        const char *func;
        int line;
        const char *file;
    } SceKernelDebugInfo;
    typedef uintptr_t tai_hook_ref_t;
    typedef struct { size_t size; } tai_module_info_t;
    typedef int (*SceSysEventHandler)(int, int, void *, void *);
    typedef int64_t SceOff;
    typedef struct SceVfsVnode SceVfsVnode;
    typedef struct SceVfsFile SceVfsFile;

    #define KERNEL_PID 0x10005
    #define SCE_EVENT_WAITOR 1
    #define SCE_EVENT_WAITCLEAR 2
    #define SCE_EVENT_WAITMULTIPLE 0x1000
    /* With the names of the real one: an argument must not use them. */
    #define TAI_CONTINUE(type, hook, ...) ({ \
        uintptr_t cur, next = 0xBAD; \
        cur = (uintptr_t)(hook); \
        (void)next; \
        (type)fake_continue(cur); \
    })

    int fake_continue(tai_hook_ref_t reference);
    int ksceVopPread(SceVfsVnode *device, SceVfsFile *file, void *data,
        SceSize size, SceOff offset, SceSize *done);
    int ksceVopPwrite(SceVfsVnode *device, SceVfsFile *file, const void *data,
        SceSize size, SceOff offset, SceSize *done);
    int ksceRtcGetCurrentTick(SceRtcTick *tick);
    int ksceKernelLockMutex(SceUID id, int count, SceUInt *timeout);
    int ksceKernelUnlockMutex(SceUID id, int count);
    SceUID ksceKernelCreateMutex(const char *name, int a, int b, void *c);
    int ksceKernelDeleteMutex(SceUID id);
    SceUID ksceKernelCreateEventFlag(const char *name, int a, int b, void *c);
    int ksceKernelDeleteEventFlag(SceUID id);
    int ksceKernelSetEventFlag(SceUID id, unsigned int bits);
    int ksceKernelClearEventFlag(SceUID id, unsigned int bits);
    int ksceKernelWaitEventFlag(SceUID id, unsigned int bits,
        unsigned int mode, unsigned int *out, SceUInt *timeout);
    SceUID ksceKernelCreateThread(const char *name,
        int (*entry)(SceSize, void *), int priority, SceSize stack,
        unsigned int attributes, int cpu_mask, const void *option);
    int ksceKernelStartThread(SceUID id, SceSize size, void *argument);
    int ksceKernelWaitThreadEnd(SceUID id, int *result, SceUInt *timeout);
    int ksceKernelDeleteThread(SceUID id);
    int ksceKernelDelayThread(unsigned int delay);
    int64_t ksceKernelGetSystemTimeWide(void);
    int ksceKernelRegisterSysEventHandler(const char *name,
        SceSysEventHandler handler, void *argument);
    void ksceKernelPanic(const SceKernelDebugInfo *info, const void *lr);
    int ksceKernelCheckDipsw(unsigned int bit);
    int ksceIoSync(const char *device, unsigned int unknown);
    typedef struct { int d; } SceIoDirent;
    SceUID ksceIoDopen(const char *name);
    int ksceIoDread(SceUID id, SceIoDirent *entry);
    int ksceKernelGetThreadId(void);
    int ksceIoDclose(SceUID id);
    int ksceSysconGetHardwareInfo(void);
    int kscePowerRequestColdReset(void);
    int kscePowerIsPowerOnline(void);
    int kscePowerGetBatteryLifePercent(void);
    int taiGetModuleInfoForKernel(SceUID pid, const char *name,
        tai_module_info_t *info);
    SceUID taiHookFunctionImportForKernel(SceUID pid,
        tai_hook_ref_t *reference, const char *module, uint32_t library,
        uint32_t function, const void *hook);
    int taiHookReleaseForKernel(SceUID id, tai_hook_ref_t reference);
"""

KERNEL_HEADERS = {
    "fake.h": FAKE_KERNEL,
    **{name: '#include "fake.h"\n' for name in (
        "psp2kern/io/dirent.h",
        "psp2kern/io/fcntl.h",
        "psp2kern/kernel/debug.h",
        "psp2kern/kernel/dipsw.h",
        "psp2kern/kernel/rtc.h",
        "psp2kern/kernel/suspend.h",
        "psp2kern/kernel/syscon.h",
        "psp2kern/kernel/threadmgr.h",
        "psp2kern/kernel/threadmgr/event_flags.h",
        "psp2kern/power.h",
        "psp2kern/vfs.h",
        "taihen.h",
    )},
}

# The module itself is included, so that its threads can be run step by step.
# By its path: there is a recover.c in src as well.
KERNEL_MAIN = f"""
    #include "{ROOT}/kernel/recover.c"
""" + r"""
    #include <stdio.h>
""" + CHECK + r"""
    #define SECOND 1000000ull

    static uint64_t now_us = 1;
    static SceRtcTick system_alarm, rtc_now;
    static int system_mode, last_mode;
    static uint32_t last_alarm;
    static int alarms, alarm_result;
    static int shared_flag, wait_result, delays;
    static int online, percent = 80;

    int kscePowerIsPowerOnline(void) { return online; }
    int kscePowerGetBatteryLifePercent(void) { return percent; }
    static int resets, panics, cold_requests, syncs;
    static int board = 0x00805038, retail_cp, development_mode;
    static int hook_result, event_result, thread_result = 100, timer_result;
    static int threads, running, locked, continued;
    static unsigned int factor;
    static int hooks, released;
    static int storage_hooks, storage_hook_result, io_result, direct;
    static const void *shell_function, *factor_function;
    static SceSysEventHandler event;
    static SceUInt32 (*timer)(void *);
    static int timers;
    /* Ends the loop of a thread after that many rounds. */
    static int rounds;
    static unsigned int stop_feature;

    int fake_continue(tai_hook_ref_t reference)
    {
        ++continued;
        if (!reference || reference > 4)
            abort(); /* the kernel would crash */
        return reference == 2 ? (int)factor : reference > 2 ? io_result : 0;
    }
    int ksceVopPread(SceVfsVnode *device, SceVfsFile *file, void *data,
        SceSize size, SceOff offset, SceSize *done)
    {
        (void)device; (void)file; (void)data; (void)size; (void)offset;
        (void)done;
        ++direct;
        return io_result;
    }
    int ksceVopPwrite(SceVfsVnode *device, SceVfsFile *file, const void *data,
        SceSize size, SceOff offset, SceSize *done)
    {
        (void)device; (void)file; (void)data; (void)size; (void)offset;
        (void)done;
        ++direct;
        return io_result;
    }
    int ksceRtcGetAlarmTick(SceRtcTick *tick, int *mode)
    {
        *tick = system_alarm;
        if (mode)
            *mode = system_mode;
        return 0;
    }
    int ksceRtcGetCurrentTick(SceRtcTick *tick) { *tick = rtc_now; return 0; }
    SceUID ksceKernelRegisterTimer(const char *name, SceUInt32 delay,
        SceUInt32 (*handler)(void *), void *argument)
    {
        (void)name; (void)argument;
        if (delay != 10 * SECOND)
            return -1;
        ++timers;
        timer = handler;
        return timer_result;
    }
    int ksceKernelUnregisterSysEventHandler(SceUID id) { (void)id; return 0; }
    int ksceKernelLockMutex(SceUID id, int count, SceUInt *timeout)
    { (void)id; (void)timeout; locked += count; return 0; }
    int ksceKernelUnlockMutex(SceUID id, int count)
    { (void)id; locked -= count; return 0; }
    SceUID ksceKernelCreateMutex(const char *name, int a, int b, void *c)
    { (void)name; (void)a; (void)b; (void)c; return 1; }
    int ksceKernelDeleteMutex(SceUID id) { (void)id; return 0; }
    SceUID ksceKernelCreateEventFlag(const char *name, int a, int b, void *c)
    {
        (void)b; (void)c;
        /* 1 waiter, or 2: as many as they like. */
        if (!strcmp(name, "vitacompanion_watch"))
            shared_flag = a == SCE_EVENT_WAITMULTIPLE;
        return strcmp(name, "vitacompanion_watch") ? 1 : 2;
    }
    int ksceKernelDeleteEventFlag(SceUID id) { (void)id; return 0; }
    int ksceKernelSetEventFlag(SceUID id, unsigned int bits)
    { (void)id; (void)bits; return 0; }
    int ksceKernelClearEventFlag(SceUID id, unsigned int bits)
    { (void)id; (void)bits; return 0; }
    int ksceKernelWaitEventFlag(SceUID id, unsigned int bits,
        unsigned int mode, unsigned int *out, SceUInt *timeout)
    {
        (void)bits; (void)mode; (void)out;
        if (--rounds <= 0)
            active &= ~stop_feature;
        /* Another thread of the four waits already. */
        if (wait_result < 0 || (id == 2 && !shared_flag))
            return -1;
        now_us += *timeout;
        return (int)0x80028005;
    }
    SceUID ksceKernelCreateThread(const char *name,
        int (*entry)(SceSize, void *), int priority, SceSize stack,
        unsigned int attributes, int cpu_mask, const void *option)
    {
        (void)name; (void)entry; (void)priority; (void)stack;
        (void)attributes; (void)cpu_mask; (void)option;
        if (thread_result >= 0)
            ++threads;
        return thread_result;
    }
    int ksceKernelStartThread(SceUID id, SceSize size, void *argument)
    { (void)id; (void)size; (void)argument; ++running; return 0; }
    int ksceKernelWaitThreadEnd(SceUID id, int *result, SceUInt *timeout)
    { (void)id; (void)result; (void)timeout; --running; return 0; }
    int ksceKernelDeleteThread(SceUID id) { (void)id; --threads; return 0; }
    int ksceKernelDelayThread(unsigned int delay)
    { now_us += delay; ++delays; return 0; }
    int64_t ksceKernelGetSystemTimeWide(void) { return (int64_t)now_us; }
    int ksceKernelRegisterSysEventHandler(const char *name,
        SceSysEventHandler handler, void *argument)
    { (void)name; (void)argument; event = handler; return event_result; }
    void ksceKernelPanic(const SceKernelDebugInfo *info, const void *lr)
    { (void)info; (void)lr; ++panics; }
    int ksceKernelCheckDipsw(unsigned int bit)
    { return bit == 0x9F && development_mode; }
    int ksceIoSync(const char *device, unsigned int unknown)
    { (void)device; (void)unknown; ++syncs; return 0; }
    static char opened[64];
    static int open_folders, open_result = 7;
    /* The devices of ux0: and ur0:, and one of another volume. */
    static __attribute__((unused)) char device_ux0, device_ur0, device_other;
    #define DEVICE(name) ((SceVfsVnode *)&device_##name)
    static int current_thread, opening;
    static void (*while_reading)(int volume);
    int ksceKernelGetThreadId(void) { return current_thread; }
    SceUID ksceIoDopen(const char *name)
    {
        strcat(opened, name);
        open_folders += open_result >= 0;
        opening = strcmp(name, "ux0:/") != 0;
        return open_result;
    }
    /* One read of the device, by the storage thread. */
    int ksceIoDread(SceUID id, SceIoDirent *entry)
    {
        SceSize done;
        int io = io_result;

        (void)id; (void)entry;
        if (while_reading)
            while_reading(opening);
        current_thread = storage_thread_id;
        io_result = 0;
        if (storage_hook_result >= 0)
            device_read(opening ? DEVICE(ur0) : DEVICE(ux0), NULL, NULL, 1, 0,
                &done);
        io_result = io;
        current_thread = 0;
        return 1;
    }
    int ksceIoDclose(SceUID id)
    { open_folders -= id == open_result; return 0; }
    int ksceSysconGetHardwareInfo(void) { return board; }
    int kscePowerRequestColdReset(void) { ++cold_requests; return 0; }
    int taiGetModuleInfoForKernel(SceUID pid, const char *name,
        tai_module_info_t *info)
    {
        (void)pid; (void)info;
        return !strcmp(name, "retail_cp") && retail_cp ? 0 : -1;
    }
    SceUID taiHookFunctionImportForKernel(SceUID pid,
        tai_hook_ref_t *reference, const char *module, uint32_t library,
        uint32_t function, const void *hook)
    {
        (void)pid;
        if (library == 0x40FD29C7 && !strcmp(module, "SceExfatfs"))
        {
            if (storage_hook_result < 0)
                return storage_hook_result;
            if (function == 0xABBC80E3 && hook == (const void *)device_read)
                *reference = 3;
            else if (function == 0xA53C040D &&
                hook == (const void *)device_write)
                *reference = 4;
            else
                return -6;
            ++storage_hooks;
            return 20;
        }
        if (library != 0x1590166F || hook_result < 0)
            return -5;
        ++hooks;
        if (!strcmp(module, "SceAppMgr") && function == 0x2B7C7CF4)
        {
            shell_function = hook;
            *reference = 1;
        }
        else if (!strcmp(module, "SceVshBridge") && function == 0x9F26222A)
        {
            factor_function = hook;
            *reference = 2;
        }
        else
            return -6;
        return 10;
    }
    int taiHookReleaseForKernel(SceUID id, tai_hook_ref_t reference)
    { (void)id; (void)reference; ++released; return 0; }

    int vitacompanion_syscon_set_alarm(uint32_t half_seconds, int mode)
    {
        ++alarms;
        last_alarm = half_seconds;
        last_mode = mode;
        return alarm_result;
    }
    int vitacompanion_syscon_cold_reset(void) { ++resets; return 0; }

    static __attribute__((unused)) void run_alarm_thread(int count)
    {
        rounds = count;
        stop_feature = VITACOMPANION_RECOVER_FREEZE;
        alarm_thread(0, NULL);
    }

    /* Every counter goes on but those in stuck. */
    static __attribute__((unused)) void timer_rounds(int count, unsigned int stuck)
    {
        int cpu;

        while (count-- > 0)
        {
            for (cpu = 0; cpu < CPUS; ++cpu)
                if (!(stuck & 1u << cpu))
                    ++beats[cpu];
            now_us += 10 * SECOND;
            timer_handler(NULL);
        }
    }
"""

STUCK_STORAGE = r"""
    /* The four threads find the time for it, and the storage not. */
    static void stuck(int count)
    {
        int cpu;

        while (count-- > 0)
        {
            now_us += 10 * SECOND;
            for (cpu = 0; cpu < CPUS; ++cpu)
                ++beats[cpu];
            check_counters(&observers[0]);
            timer_handler(NULL);
        }
    }

    /* As after one round that worked. */
    static __attribute__((unused)) void wait_for_ux0(void)
    {
        read_folder("ux0:/", read_folder("ux0:/", NULL));
    }
"""

USER_HEADERS = {
    "psp2/io/fcntl.h": """
        #pragma once
        int sceIoSync(const char *device, unsigned int flags);
    """,
    "psp2/kernel/threadmgr.h": r"""
        #pragma once
        typedef int SceUID;
        SceUID sceKernelCreateThread(const char *name,
            int (*entry)(unsigned int, void *), int priority,
            unsigned int stack, unsigned int attributes, int cpu,
            const void *option);
        int sceKernelStartThread(SceUID id, unsigned int size, void *argument);
        int sceKernelDeleteThread(SceUID id);
        int sceKernelWaitThreadEnd(SceUID id, int *result, unsigned int *timeout);
        int sceKernelExitDeleteThread(int result);
        int sceKernelDelayThread(unsigned int delay);
    """,
}

USER_MAIN = r"""
    #include "recover.h"
    #include "cmd_definitions.h"

    #include <psp2/kernel/threadmgr.h>
    #include <stdint.h>
    #include <stdio.h>
    #include <string.h>
    #include <vitacompanion_kernel.h>
""" + CHECK + r"""
    #define BOTH (VITACOMPANION_RECOVER_FREEZE | VITACOMPANION_RECOVER_CRASH)
    #define BUTTON 0x14
    #define ALARM 0x01
    #define CRASH_REBOOT 0x17
    #define COLD_RESET 0x04

    volatile int run = 1;
    static char out[65536];
    static char saved_mode[16], saved_starts[16];
    static int save_result, set_result, sets, abi, factor, factor_result;
    static unsigned int last_set, state, mask_bits;
    static int (*thread)(unsigned int, void *);
    static unsigned int slept;
    static unsigned int stop_after;
    static int syncs;

    int sceIoSync(const char *device, unsigned int flags)
    {
        syncs += !strcmp(device, "ur0:") && !flags;
        return 0;
    }
    int vitaCompanionKernelGetApiVersion(void)
    {
        return VITACOMPANION_KERNEL_ABI_VERSION - abi;
    }
    int vitaCompanionKernelRecoverState(void) { return (int)state; }
    int vitaCompanionKernelRecoverSet(unsigned int flags)
    {
        ++sets;
        last_set = flags;
        state = VITACOMPANION_RECOVER_STARTED;
        if (set_result == VITACOMPANION_RECOVER_ERROR_MODEL)
            flags &= ~(unsigned int)VITACOMPANION_RECOVER_FREEZE;
        else if (set_result < 0 && flags)
            return set_result;
        state |= flags;
        if (flags & VITACOMPANION_RECOVER_CRASH)
            state |= VITACOMPANION_RECOVER_SHELL |
                VITACOMPANION_RECOVER_STORAGE;
        return set_result < 0 && last_set ? set_result : 0;
    }
    int vitaCompanionKernelSysconRead(int item, unsigned int offset,
        void *buffer, unsigned int size)
    {
        if (item != VITACOMPANION_SYSCON_WAKE_FACTOR || offset || size < 2)
            return -1;
        ((uint8_t *)buffer)[0] = (uint8_t)factor;
        ((uint8_t *)buffer)[1] = 0xFF;
        return factor_result < 0 ? factor_result : 2;
    }
    int vitaCompanionKernelSysconChange(unsigned int bits,
        unsigned int values, vitacompanion_syscon_change *change)
    {
        if (bits || values)
            return -1;
        memset(change, 0, sizeof(*change));
        change->before.wake_mask_off = 0x0B121E00 | mask_bits;
        change->before.wake_mask_suspend = 0x001C0201 | mask_bits;
        return 0;
    }
    static int get_text(const char *text, char *value, size_t capacity)
    {
        if (!text[0] || strlen(text) >= capacity)
            return -1;
        strcpy(value, text);
        return 0;
    }
    static int set_text(char *text, const char *value)
    {
        if (save_result >= 0)
            strcpy(text, value);
        return save_result;
    }
    /* The mode is a setting, and the count is not for the user. */
    int config_get(const char *key, char *value, size_t capacity)
    {
        return strcmp(key, "restart_on_crash") ? -1 :
            get_text(saved_mode, value, capacity);
    }
    int config_set(const char *key, const char *value)
    { return strcmp(key, "restart_on_crash") ? -1 : set_text(saved_mode, value); }
    int state_get(const char *key, char *value, size_t capacity)
    {
        return strcmp(key, "restart_on_crash_count") ? -1 :
            get_text(saved_starts, value, capacity);
    }
    int state_set(const char *key, const char *value)
    { return strcmp(key, "restart_on_crash_count") ? -1 : set_text(saved_starts, value); }
    SceUID sceKernelCreateThread(const char *name,
        int (*entry)(unsigned int, void *), int priority, unsigned int stack,
        unsigned int attributes, int cpu, const void *option)
    {
        (void)name; (void)priority; (void)stack; (void)attributes;
        (void)cpu; (void)option;
        thread = entry;
        return 5;
    }
    int sceKernelStartThread(SceUID id, unsigned int size, void *argument)
    { (void)id; (void)size; (void)argument; return 0; }
    int sceKernelDeleteThread(SceUID id) { (void)id; return 0; }
    int sceKernelWaitThreadEnd(SceUID id, int *result, unsigned int *timeout)
    { (void)id; (void)result; (void)timeout; return 0; }
    int sceKernelExitDeleteThread(int result) { return result; }
    int sceKernelDelayThread(unsigned int delay)
    {
        slept += delay / 1000000;
        if (stop_after && slept >= stop_after)
            run = 0;
        return 0;
    }

    /* Turns the console on for that reason. */
    static __attribute__((unused)) int boot(int reason)
    {
        factor = reason;
        state = 0;
        sets = 0;
        last_set = 0xFFFF;
        thread = NULL;
        return recover_start();
    }

    static __attribute__((unused)) void command(char *action)
    {
        char *arguments[] = {"restart_on_crash", action};

        memset(out, 'x', sizeof(out));
        cmd_recover(arguments, 2, out);
    }
"""


def run_kernel(body):
    compile_and_run(KERNEL_MAIN + body, (), headers=KERNEL_HEADERS,
                    include_dirs=("kernel",))


def run_user(body):
    compile_and_run(USER_MAIN + body, ("src/recover.c",),
                    headers=USER_HEADERS)


class RecoverKernelTests(unittest.TestCase):
    def test_alarm_is_kept_ahead_and_never_delays_the_system(self):
        run_kernel(r"""
            int main(void)
            {
                CHECK(vitacompanion_recover_set(1) == 0);
                CHECK(vitacompanion_recover_state() == (1 | 0x10));
                CHECK(hooks == 0 && timers == 0);

                /* Every 5 s, 30 s ahead. Then the system's, which has none. */
                run_alarm_thread(3);
                CHECK(alarms == 4 && last_alarm == VITACOMPANION_NO_ALARM);
                CHECK(now_us == 1 + 15 * SECOND + 10000 && locked == 0);

                rtc_now.tick = 1000 * SECOND;
                system_alarm.tick = 1100 * SECOND;
                CHECK(push_alarm() == 0 && last_alarm == 60);
                system_alarm.tick = 1030 * SECOND;
                CHECK(push_alarm() == 0 && last_alarm == 60);
                /* Due first: at its own time and never early. */
                system_mode = 1;
                system_alarm.tick = 1010 * SECOND;
                CHECK(push_alarm() == 0 && last_alarm == 22 && !last_mode);
                system_alarm.tick = 1029 * SECOND + 999999;
                CHECK(push_alarm() == 0 && last_alarm == 60);
                /* Already due: it stays so. */
                system_alarm.tick = 990 * SECOND;
                CHECK(push_alarm() == 0 && last_alarm == 0);

                alarm_result = -1;
                active = VITACOMPANION_RECOVER_FREEZE;
                run_alarm_thread(1);
                CHECK(vitacompanion_recover_state() &
                    VITACOMPANION_RECOVER_ALARM_FAILED);
                return 0;
            }
        """)

    def test_system_alarm_is_back_before_the_console_sleeps(self):
        run_kernel(r"""
            int main(void)
            {
                CHECK(vitacompanion_recover_set(1) == 0 && event);
                rtc_now.tick = 1000 * SECOND;
                system_alarm.tick = 90000 * SECOND;
                system_mode = 1;

                /* Only the first step, and not a cancelled request. */
                CHECK(event(0, 0x100, NULL, NULL) == 0);
                CHECK(event(0, 0x101, NULL, NULL) == 0);
                CHECK(event(0, 0x102, NULL, NULL) == 0);
                CHECK(alarms == 0 && !suspending);
                CHECK(event(0, 0x20F, NULL, NULL) == 0);
                CHECK(alarms == 1 && last_alarm == 178002 && last_mode == 1);
                CHECK(locked == 0);

                /* The shell was changing it at that moment. */
                event(0, 0x401, NULL, NULL);
                CHECK(alarms == 1);
                system_alarm.tick = 1100 * SECOND;
                event(0, 0x401, NULL, NULL);
                event(0, 0x401, NULL, NULL);
                CHECK(alarms == 2 && last_alarm == 202 && last_mode == 1);
                alarms = 0;

                /* Nothing replaces it until the console is back. */
                run_alarm_thread(3);
                CHECK(alarms == 0);
                active = VITACOMPANION_RECOVER_FREEZE;
                CHECK(event(1, 0x100000, NULL, NULL) == 0);
                run_alarm_thread(1);
                CHECK(alarms == 2); /* ours, then the system's again */

                /* Off: a shutdown is left alone. */
                CHECK(vitacompanion_recover_set(0) == 0);
                alarms = 0;
                event(0, 0x20F, NULL, NULL);
                event(0, 0x401, NULL, NULL);
                CHECK(alarms == 0);
                return 0;
            }
        """)

    def test_nothing_turns_it_on_with_a_low_battery(self):
        run_kernel(r"""
            int main(void)
            {
                CHECK(vitacompanion_recover_set(3) == 0);
                percent = 20;
                CHECK(!battery_is_low());

                /* Ours is taken away, and the system's left alone after. */
                percent = 19;
                run_alarm_thread(5);
                CHECK(alarms == 1 && last_alarm == VITACOMPANION_NO_ALARM);
                CHECK(vitacompanion_recover_state() & 0x200);
                active = 3;
                CHECK(shell_gone() == 0 && continued == 1 && !cold_requests);

                /* Not known yet. */
                percent = (int)0x802B0002;
                CHECK(battery_is_low());

                percent = 5;
                online = 1;
                CHECK(!battery_is_low());
                alarms = 0;
                run_alarm_thread(2);
                CHECK(alarms == 3);
                CHECK(!(vitacompanion_recover_state() & 0x200));
                active = 3;
                CHECK(shell_gone() == 0 && cold_requests == 1);
                return 0;
            }
        """)

    def test_stuck_cpus_reset_the_console(self):
        run_kernel(r"""
            int main(void)
            {
                int cpu;

                CHECK(vitacompanion_recover_set(2) == 0);
                CHECK(threads == 5 && running == 5 && hooks == 1);

                /* Hours without a problem. */
                timer_rounds(5000, 0);
                CHECK(!resets && !panics);

                /* Any CPU, after 60 s and not before. */
                for (cpu = 0; cpu < CPUS; ++cpu)
                {
                    timer_rounds(5, 1u << cpu);
                    CHECK(!resets);
                    timer_rounds(1, 1u << cpu);
                    CHECK(resets == 1 && !panics);
                    timer_rounds(1, 0);
                    resets = 0;
                }
                timer_rounds(8, 0xF);
                CHECK(resets == 3 && !panics);
                /* The reset did not work. */
                timer_rounds(1, 0xF);
                CHECK(panics == 1);
                timer_rounds(1, 0);
                resets = panics = 0;

                /* Woken up after a while: the timer has thousands of calls to
                 * catch up with, before any thread has run. */
                event(0, 0x20F, NULL, NULL);
                timer_rounds(20, 0xF);
                CHECK(!resets);
                now_us += 8 * 3600 * SECOND;
                event(1, 0x100000, NULL, NULL);
                for (cpu = 0; cpu < 3000; ++cpu)
                    timer_handler(NULL);
                CHECK(!resets);
                timer_rounds(5, 0xF);
                CHECK(!resets);
                timer_rounds(1, 0xF);
                CHECK(resets == 1);
                return 0;
            }
        """)

    def test_threads_watch_each_other_and_start_one_timer(self):
        run_kernel(r"""
            static void watch(int cpu, int count)
            {
                active |= VITACOMPANION_RECOVER_CRASH;
                rounds = count;
                stop_feature = VITACOMPANION_RECOVER_CRASH;
                watch_thread(sizeof(cpu), &cpu);
            }

            int main(void)
            {
                CHECK(vitacompanion_recover_set(2) == 0);
                CHECK(shared_flag && !delays);
                watch(1, 6);
                CHECK(!delays); /* they wait, and do not spin */
                CHECK(beats[1] == 6 && !timers && !resets);
                watch(1, 1);
                CHECK(resets == 1); /* the three others never ran */
                watch(0, 1);
                CHECK(timers == 1);
                watch(0, 1);
                CHECK(timers == 1);

                /* It ends once it is not wanted, and can then start again. */
                CHECK(timer_handler(NULL) == 0 && !timer_running);
                watch(0, 1);
                CHECK(timers == 2);

                timer_handler(NULL);
                timer_result = -1;
                watch(0, 1);
                CHECK(timers == 3 && !timer_running);
                CHECK(vitacompanion_recover_state() &
                    VITACOMPANION_RECOVER_TIMER_FAILED);

                /* Not even if the wait itself fails. */
                wait_result = -1;
                watch(2, 5);
                CHECK(delays == 5);
                return 0;
            }
        """)

    def test_stuck_storage_resets_the_console(self):
        run_kernel(STUCK_STORAGE + r"""
            int main(void)
            {
                int i;

                CHECK(vitacompanion_recover_set(2) == 0);
                CHECK(vitacompanion_recover_state() &
                    VITACOMPANION_RECOVER_STORAGE);

                /* Both volumes, and nothing stays open. */
                rounds = 1;
                stop_feature = VITACOMPANION_RECOVER_CRASH;
                storage_thread(0, NULL);
                CHECK(!strcmp(opened, "ux0:/ur0:/") && !open_folders);
                CHECK(beats[STORAGE] == 1);
                /* No memory card: that is an answer. */
                active = VITACOMPANION_RECOVER_CRASH;
                open_result = -1;
                rounds = 3;
                storage_thread(0, NULL);
                CHECK(beats[STORAGE] == 4 && !open_folders);
                active = VITACOMPANION_RECOVER_CRASH;
                CHECK(!storage_is_counted());

                open_result = 7;
                wait_for_ux0();
                CHECK(storage_is_counted());
                for (i = 0; i < 100; ++i)
                {
                    ++beats[STORAGE];
                    stuck(5); /* slow, but it goes on */
                }
                stuck(1);
                CHECK(!resets);
                stuck(1);
                CHECK(resets == 1 && !panics);
                stuck(3);
                CHECK(resets == 4 && panics == 1);

                /* Left alone with a low battery, and as long again after. */
                ++beats[STORAGE];
                stuck(1);
                resets = panics = 0;
                percent = 10;
                stuck(200);
                CHECK(!resets && !panics);
                online = 1;
                stuck(5);
                CHECK(!resets);
                stuck(1);
                CHECK(resets == 1 && !panics);

                /* Not while the console goes to sleep. */
                ++beats[STORAGE];
                stuck(1);
                resets = 0;
                event(0, 0x20F, NULL, NULL);
                stuck(200);
                event(1, 0x100000, NULL, NULL);
                stuck(6);
                CHECK(!resets);
                stuck(1);
                CHECK(resets == 1);

                CHECK(vitacompanion_recover_set(0) == 0 && !threads);
                CHECK(!(vitacompanion_recover_state() &
                    VITACOMPANION_RECOVER_STORAGE));
                return 0;
            }
        """)

    def test_slow_storage_is_not_stuck(self):
        run_kernel(STUCK_STORAGE + r"""
            int main(void)
            {
                SceSize done;
                int i;

                CHECK(vitacompanion_recover_set(1) == 0 && !storage_hooks);
                CHECK(vitacompanion_recover_set(2) == 0 && storage_hooks == 2);
                CHECK(hooks == 1);
                wait_for_ux0();
                continued = 0;

                /* An hour of writing zeros, and then of reading, while opening
                 * a folder waits. One transfer a minute is enough. */
                for (i = 0; i < 60; ++i)
                {
                    stuck(5);
                    CHECK(device_write(DEVICE(ux0), NULL, NULL, 1, 1ll << 40,
                        &done) == 0);
                    stuck(1);
                }
                for (i = 0; i < 60; ++i)
                {
                    stuck(5);
                    CHECK(device_read(DEVICE(ux0), NULL, NULL, 1, 1ll << 40,
                        &done) == 0);
                    stuck(1);
                }
                CHECK(!resets && !panics && continued == 120 && !direct);

                /* Tried again and again without success. */
                io_result = (int)0x80010005;
                for (i = 0; i < 6; ++i)
                {
                    CHECK(!resets);
                    CHECK(device_read(DEVICE(ux0), NULL, NULL, 1, 0,
                        &done) == io_result);
                    CHECK(device_write(DEVICE(ux0), NULL, NULL, 1, 0,
                        &done) == io_result);
                    stuck(1);
                }
                CHECK(resets == 1);

                /* The other volumes are as busy as ever. */
                count_storage();
                stuck(1);
                io_result = resets = 0;
                for (i = 0; i < 6; ++i)
                {
                    CHECK(!resets);
                    CHECK(device_write(DEVICE(other), NULL, NULL, 1, 0, &done) == 0);
                    CHECK(device_write(DEVICE(ur0), NULL, NULL, 1, 0, &done) == 0);
                    stuck(1);
                }
                CHECK(resets == 1);

                /* A read may still be in there: only the unload removes them. */
                CHECK(vitacompanion_recover_set(0) == 0 && released == 1);
                CHECK(vitacompanion_recover_set(2) == 0 && storage_hooks == 2);
                released = 0;
                timer_running = 0;
                vitacompanion_recover_term();
                CHECK(released == 3 && !storage_is_counted());
                return 0;
            }
        """)

    def test_storage_hook_is_called_before_it_has_its_reference(self):
        run_kernel(r"""
            int main(void)
            {
                SceSize done;

                io_result = 7;
                watched_device = DEVICE(ux0);
                CHECK(device_read(DEVICE(ux0), NULL, NULL, 1, 0, &done) == 7);
                CHECK(device_write(DEVICE(ux0), NULL, NULL, 1, 0, &done) == 7);
                CHECK(direct == 2 && !continued && beats[STORAGE] == 2);
                return 0;
            }
        """)

    def test_each_round_learns_the_devices(self):
        run_kernel(STUCK_STORAGE + r"""
            static SceVfsVnode *seen[8];
            static int reads;

            static void look(int volume)
            {
                (void)volume;
                seen[reads++] = watched_device;
                /* It sleeps and wakes up in the second round. */
                if (reads == 4)
                    ++session;
            }

            int main(void)
            {
                CHECK(vitacompanion_recover_set(2) == 0);
                while_reading = look;
                stop_feature = VITACOMPANION_RECOVER_CRASH;
                rounds = 4;
                storage_thread(0, NULL);
                CHECK(reads == 8 && beats[STORAGE] == 4);
                CHECK(!seen[0] && !seen[1]);
                CHECK(seen[2] == DEVICE(ux0) && seen[3] == DEVICE(ur0));
                CHECK(!seen[4] && !seen[5]);
                CHECK(seen[6] == DEVICE(ux0) && seen[7] == DEVICE(ur0));

                /* The card is gone: whatever comes next is a new one. */
                open_result = -1;
                CHECK(!read_folder("ux0:/", DEVICE(ux0)));

                /* Not learned yet, so as if nothing could be counted. */
                open_result = 7;
                while_reading = NULL;
                count_storage();
                read_folder("ux0:/", NULL);
                stuck(2); /* the first after it woke up does not count */
                stuck(59);
                CHECK(!resets);
                stuck(1);
                CHECK(resets == 1);
                return 0;
            }
        """)

    def test_storage_that_cannot_be_counted_gets_ten_minutes(self):
        run_kernel(STUCK_STORAGE + r"""
            int main(void)
            {
                storage_hook_result = -5;
                /* Everything else works. */
                CHECK(vitacompanion_recover_set(2) == 0 && threads == 5);
                wait_for_ux0();
                stuck(1);
                stuck(59);
                CHECK(!resets);
                stuck(1);
                CHECK(resets == 1 && !panics);
                stuck(3);
                CHECK(panics == 1);

                /* The next time, they may work. */
                storage_hook_result = 0;
                CHECK(vitacompanion_recover_set(0) == 0);
                CHECK(vitacompanion_recover_set(2) == 0 && storage_hooks == 2);
                return 0;
            }
        """)

    def test_dead_shell_restarts_the_console(self):
        run_kernel(r"""
            int main(void)
            {
                CHECK(vitacompanion_recover_set(2) == 0);
                CHECK(shell_function == (const void *)shell_gone);
                CHECK(vitacompanion_recover_state() & 0x20);
                CHECK(shell_gone() == 0 && cold_requests == 1);
                CHECK(!resets && !continued);

                /* ScePower's restart is not safe there. */
                development_mode = 1;
                CHECK(shell_gone() == 0 && resets == 1 && syncs == 8);

                /* retail-cp has this hook: only the threads are watched. */
                CHECK(vitacompanion_recover_set(0) == 0);
                CHECK(released == 1 && threads == 0);
                CHECK(shell_gone() == 0 && continued == 1);
                hooks = 0;
                retail_cp = 1;
                CHECK(vitacompanion_recover_set(2) == 0);
                CHECK(!hooks && threads == 5);
                CHECK((vitacompanion_recover_state() & 0x60) == 0x40);
                return 0;
            }
        """)

    def test_only_our_start_hides_the_alarm_from_the_shell(self):
        run_kernel(r"""
            int main(void)
            {
                CHECK(vitacompanion_recover_set(1) == 0 && hooks == 0);
                CHECK(vitacompanion_recover_set(4) == 0 && hooks == 1);
                CHECK(factor_function == (const void *)get_wakeup_factor);
                factor = 0xFF01;
                CHECK(get_wakeup_factor() == 0xFF14);
                factor = 0xFF81; /* the system's alarm, out of standby */
                CHECK(get_wakeup_factor() == 0xFF81);
                factor = 0xFF17;
                CHECK(get_wakeup_factor() == 0xFF17);
                /* The shell may ask at any time. */
                CHECK(vitacompanion_recover_set(0) == 0 && !released);
                return 0;
            }
        """)

    def test_failures_leave_nothing_half_done(self):
        run_kernel(r"""
            int main(void)
            {
                CHECK(vitacompanion_recover_state() == 0);
                CHECK(vitacompanion_recover_set(8) ==
                    VITACOMPANION_RECOVER_ERROR_ARGUMENT);
                CHECK(vitacompanion_recover_state() == 0);

                board = 0x00703030; /* PS TV */
                CHECK(vitacompanion_recover_set(1) ==
                    VITACOMPANION_RECOVER_ERROR_MODEL);
                CHECK(!active && !threads);
                board = 0x00406000;

                /* A shutdown could not be told from a freeze. */
                event_result = -7;
                CHECK(vitacompanion_recover_set(1) == -7);
                CHECK(!active && !threads);
                event_result = 0;
                thread_result = -8;
                CHECK(vitacompanion_recover_set(3) == -8);
                CHECK(!active && !threads && released == 1);
                thread_result = 100;
                hook_result = -1;
                CHECK(vitacompanion_recover_set(2) == -5);
                CHECK(!active && !threads);
                hook_result = 0;
                CHECK(vitacompanion_recover_set(3) == 0);
                CHECK(threads == 6);
                CHECK(vitacompanion_recover_set(3) == 0 && threads == 6);
                CHECK(vitacompanion_recover_set(0) == 0 && threads == 0);

                /* A PS TV: everything else still works. */
                board = 0x00703030;
                CHECK(vitacompanion_recover_set(3) ==
                    VITACOMPANION_RECOVER_ERROR_MODEL);
                CHECK(active == VITACOMPANION_RECOVER_CRASH && threads == 5);
                return 0;
            }
        """)


class RecoverUserTests(unittest.TestCase):
    def test_off_by_default(self):
        run_user(r"""
            int main(void)
            {
                CHECK(boot(CRASH_REBOOT) == 0);
                CHECK(!sets && !thread && !saved_starts[0]);
                strcpy(saved_mode, "nonsense");
                CHECK(boot(CRASH_REBOOT) == 0 && !sets);
                /* An older kernel module. */
                strcpy(saved_mode, "on");
                abi = 1;
                CHECK(boot(BUTTON) < 0 && !sets);
                command("on");
                CHECK(!sets && strstr(out, "Error: The kernel module"));
                return 0;
            }
        """)

    def test_three_automatic_starts_then_a_pause(self):
        run_user(r"""
            int main(void)
            {
                strcpy(saved_mode, "on");
                CHECK(boot(BUTTON) == 0 && last_set == BOTH && !thread);

                CHECK(boot(ALARM) == 0);
                CHECK(last_set == (BOTH | VITACOMPANION_RECOVER_KEEP_ON));
                CHECK(!strcmp(saved_starts, "1") && thread && syncs == 1);
                CHECK(boot(CRASH_REBOOT) == 0 && last_set == BOTH);
                /* The third: it stays on, and the next crash is the last. */
                CHECK(boot(ALARM) == 0);
                CHECK(last_set == VITACOMPANION_RECOVER_KEEP_ON);
                CHECK(!strcmp(saved_starts, "3"));
                command("status");
                CHECK(strstr(out, "Paused after 3 starts"));
                CHECK(boot(ALARM) == 0 && !(last_set & BOTH));
                CHECK(!strcmp(saved_starts, "3"));

                /* Five minutes later. */
                slept = 0;
                thread(0, NULL);
                CHECK(slept == 300 && last_set == BOTH);
                CHECK(!strcmp(saved_starts, "0"));

                /* The button starts again from 0. */
                strcpy(saved_starts, "3");
                CHECK(boot(BUTTON) == 0 && last_set == BOTH);
                CHECK(!strcmp(saved_starts, "0") && !thread);
                return 0;
            }
        """)

    def test_a_reboot_that_was_asked_for_resets_the_count(self):
        run_user(r"""
            int main(void)
            {
                /* Off: nothing to write. */
                CHECK(boot(BUTTON) == 0);
                recover_expect_reboot();
                CHECK(!saved_starts[0] && !syncs);

                strcpy(saved_mode, "on");
                strcpy(saved_starts, "2");
                CHECK(boot(COLD_RESET) == 0 && !(last_set & BOTH));
                recover_expect_reboot();
                CHECK(boot(COLD_RESET) == 0 && last_set == BOTH);
                CHECK(!strcmp(saved_starts, "0") && !thread);

                /* Only that one: a loop after it is still a loop. */
                CHECK(boot(COLD_RESET) == 0 && !strcmp(saved_starts, "1"));
                CHECK(boot(CRASH_REBOOT) == 0 && last_set == BOTH);
                CHECK(boot(COLD_RESET) == 0 && !(last_set & BOTH));

                /* Loaded again before the restart. */
                recover_expect_reboot();
                CHECK(recover_start() == 0 && last_set == BOTH);

                /* It would be forgiven again at every start. */
                recover_expect_reboot();
                save_result = -1;
                CHECK(boot(COLD_RESET) == 0 && !(last_set & BOTH));
                return 0;
            }
        """)

    def test_a_count_that_cannot_be_trusted_pauses(self):
        run_user(r"""
            int main(void)
            {
                strcpy(saved_mode, "on");
                save_result = -1;
                CHECK(boot(CRASH_REBOOT) == 0 && !(last_set & BOTH));
                slept = 0;
                thread(0, NULL);
                CHECK(slept == 300 && !(last_set & BOTH));
                save_result = 0;

                strcpy(saved_starts, "x");
                CHECK(boot(CRASH_REBOOT) == 0 && !(last_set & BOTH));
                strcpy(saved_starts, "0");
                factor_result = -1;
                CHECK(boot(BUTTON) == 0);
                CHECK(!strcmp(saved_starts, "1") && last_set == BOTH);
                return 0;
            }
        """)

    def test_loading_the_plugin_again_is_not_a_start(self):
        run_user(r"""
            int main(void)
            {
                strcpy(saved_mode, "on");
                CHECK(boot(CRASH_REBOOT) == 0);
                CHECK(!strcmp(saved_starts, "1"));
                thread = NULL;
                CHECK(recover_start() == 0 && recover_start() == 0);
                CHECK(!strcmp(saved_starts, "1") && thread);
                CHECK(last_set == BOTH);

                /* Unloaded before the five minutes: no reset. */
                slept = 0;
                stop_after = 10;
                thread(0, NULL);
                CHECK(slept == 10 && !strcmp(saved_starts, "1"));
                recover_end();
                return 0;
            }
        """)

    def test_command(self):
        run_user(r"""
            int main(void)
            {
                CHECK(boot(BUTTON) == 0);
                CHECK(!recover_is_enabled());
                command("on");
                CHECK(recover_is_enabled());
                CHECK(!strcmp(saved_mode, "on") && last_set == BOTH);
                CHECK(strstr(out, "Restart after a crash: on\n"));
                CHECK(strstr(out, "SceShell crash: the console restarts\n"));
                CHECK(strstr(out, "Stuck storage: the console restarts\n"));
                CHECK(strstr(out, "see `syscon enable alarm`"));
                mask_bits = 2;
                command("on");
                CHECK(strstr(out, "Total freeze: the console turns on again\n"));
                CHECK(!strstr(out, "syscon enable"));
                state |= VITACOMPANION_RECOVER_ALARM_FAILED;
                command("status");
                CHECK(strstr(out, "Error: the alarm cannot be set"));

                state = 3 | 0x420 | VITACOMPANION_RECOVER_LOW_BATTERY;
                command("status");
                CHECK(strstr(out, "stays off, the battery is below 20%"));
                CHECK(strstr(out, "SceShell crash: the console turns off\n"));
                CHECK(strstr(out, "Stuck storage: the console stays stuck, the battery"));
                /* An older kernel module does not notice it. */
                state = 3 | 0x20;
                command("status");
                CHECK(strstr(out, "Stuck storage: the console stays stuck\n"));

                /* Refused: as it was before. */
                command("off");
                CHECK(!strcmp(saved_mode, "off") && last_set == 0);
                CHECK(strstr(out, "Restart after a crash: off\n"));
                CHECK(strstr(out, "Total freeze: the console turns off\n"));
                set_result = -5;
                command("on");
                CHECK(strstr(out, "Error: Could not change it"));
                CHECK(!strcmp(saved_mode, "off") && !recover_is_enabled());
                set_result = 0;
                command("freeze");
                CHECK(strstr(out, "Error: value should be 'off' or 'on'"));

                /* A PS TV: all but the alarm. */
                set_result = VITACOMPANION_RECOVER_ERROR_MODEL;
                command("on");
                CHECK(!strstr(out, "Error") && !strcmp(saved_mode, "on"));
                CHECK(strstr(out, "Total freeze: the console turns off\n"));
                CHECK(strstr(out, "SceShell crash: the console restarts\n"));
                CHECK(boot(BUTTON) == 0);
                set_result = 0;

                save_result = -1;
                command("on");
                CHECK(strstr(out, "Error: Could not save it"));
                CHECK(strstr(out, "Restart after a crash: on\n"));
                return 0;
            }
        """)


class RecoverBuildTests(unittest.TestCase):
    def test_exported_and_built(self):
        exports = (ROOT / "kernel" / "vitacompanion_kernel.yml").read_text()
        cmake = (ROOT / "CMakeLists.txt").read_text()

        self.assertIn("vitaCompanionKernelRecoverSet", exports)
        self.assertIn("vitaCompanionKernelRecoverState", exports)
        self.assertIn("kernel/recover.c", cmake)
        self.assertIn("src/recover.c", cmake)

    def test_modules_that_crash_are_never_part_of_the_build(self):
        cmake = (ROOT / "CMakeLists.txt").read_text()

        self.assertTrue((ROOT / "tests" / "device" / "CMakeLists.txt").exists())
        self.assertNotIn("tests/device", cmake)
        self.assertNotIn("add_subdirectory", cmake)


if __name__ == "__main__":
    unittest.main()
