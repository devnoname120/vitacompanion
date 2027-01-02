/*
 * Turns the console back on after a crash: see docs/auto-power-on.md.
 *
 * Total freeze (part B). Syscon cuts the power after 20 s without any traffic.
 * It also has an alarm that turns the console on: a thread keeps it 30 s ahead,
 * so that it only goes off when the thread cannot run anymore. The system's own
 * alarm is put back before the console sleeps, restarts or turns off.
 *
 * Partial crash (part C). Any interrupt that talks to Syscon keeps it from
 * cutting the power. So one thread per CPU counts, and the threads and a timer
 * interrupt check that all four still do. SceAppMgr turns the console off when
 * SceShell is gone: it is made to restart it instead.
 *
 * Stuck storage. The CPUs are fine then, but whatever opens a file waits for
 * good: apps, FTP, and also the menu that turns the console off. So another
 * thread reads a folder of each volume again and again, and counts as well. A
 * slow operation makes it wait too, but keeps finishing reads and writes of the
 * same device: those count as well.
 */
#include "recover.h"

#include "syscon.h"

#include <psp2kern/io/dirent.h>
#include <psp2kern/io/fcntl.h>
#include <psp2kern/kernel/debug.h>
#include <psp2kern/kernel/dipsw.h>
#include <psp2kern/kernel/rtc.h>
#include <psp2kern/kernel/suspend.h>
#include <psp2kern/kernel/syscon.h>
#include <psp2kern/kernel/threadmgr.h>
#include <psp2kern/kernel/threadmgr/event_flags.h>
#include <psp2kern/power.h>
#include <psp2kern/vfs.h>
#include <stdint.h>
#include <string.h>
#include <taihen.h>
#include <vitacompanion_syscon.h>

/* VitaSDK has these, but does not declare them. */
int ksceRtcGetAlarmTick(SceRtcTick *tick, int *mode);
/* Calls handler in an interrupt, and again after the delay that it returns,
 * unless that is 0. */
SceUID ksceKernelRegisterTimer(const char *name, SceUInt32 delay_us,
    SceUInt32 (*handler)(void *argument), void *argument);
int ksceKernelUnregisterSysEventHandler(SceUID handler);

#define POWER_LIBRARY_NID 0x1590166F
#define REQUEST_STANDBY_NID 0x2B7C7CF4
#define GET_WAKEUP_FACTOR_NID 0x9F26222A
#define IO_LIBRARY_NID 0x40FD29C7
#define DEVICE_READ_NID 0xABBC80E3
#define DEVICE_WRITE_NID 0xA53C040D

/* The steps of a change of power state, as ScePower announces them. Threads
 * and Syscon still work in both. */
#define EVENT_SUSPEND_FIRST 0x20F
#define EVENT_SUSPEND_IDLE 0x401 /* repeated until everything is ready */
#define EVENT_RESUME_START 0x100000

#define FACTOR_MASK 0xFF /* with the bit that says that it was suspended */
#define FACTOR_ALARM 0x01
#define FACTOR_POWER_BUTTON 0x14

#define DEVELOPMENT_MODE_SWITCH 0x9F

/* As high as ScePower's own thread: when these threads cannot run, the power
 * button does not work either. A busy app is far below. */
#define PRIORITY 0x10
#define STACK_SIZE 0x1000
#define THREAD_END_TIMEOUT_US (2 * 1000 * 1000)

/* Without a charger, a console with less stays off: starting again and again
 * would empty the battery. Syscon also refuses, below about 13%. */
#define MIN_BATTERY_PERCENT 20

#define HALF_SECOND_US (500 * 1000)
#define ALARM_PERIOD_US (5 * 1000 * 1000)
#define ALARM_HALF_SECONDS 60

#define CPUS 4
#define STORAGE CPUS /* the counter after those of the CPUs */
#define COUNTERS (CPUS + 1)
#define VOLUMES 2
#define CHECK_PERIOD_US (10 * 1000 * 1000)
#define CHECKS_BEFORE_RESET 6 /* 60 s */
#define CHECKS_BEFORE_PANIC 3 /* after that, if the reset did not work */
/* 10 minutes when the reads and writes cannot be counted. To make a file larger,
 * exFAT writes zeros up to the new size with its volume locked, at about 9 MB/s.
 * That is 29 s for 256 MiB, and a reset in the middle of it is the last thing it
 * needs. */
#define UNCOUNTED_STORAGE_MORE_CHECKS 54

/* Above any app, so that a busy one cannot make the storage look stuck. */
#define STORAGE_PRIORITY 0x30
#define STORAGE_STACK_SIZE 0x4000

#define FEATURES (VITACOMPANION_RECOVER_FREEZE | VITACOMPANION_RECOVER_CRASH)

typedef struct
{
    uint64_t checked_us;
    unsigned int session;
    uint32_t beats[COUNTERS];
    unsigned int missed[COUNTERS];
} observer;

static volatile unsigned int active;
static volatile int started;
static volatile int alarm_failed;
static volatile int timer_failed;
static volatile int suspending;
static volatile unsigned int session; /* counts the resumes */

static SceUID mutex = -1; /* the alarm, against a change of power state */
static SceUID alarm_flag = -1;
static SceUID stop_flag = -1;
static SceUID event_handler = -1;
static SceUID alarm_thread_id = -1;
static SceUID watch_thread_ids[CPUS] = {-1, -1, -1, -1};
static SceUID storage_thread_id = -1;
static SceUID shell_hook = -1;
static SceUID factor_hook = -1;
static tai_hook_ref_t shell_reference;
static tai_hook_ref_t factor_reference;
static SceUID read_hook = -1;
static SceUID write_hook = -1;
static tai_hook_ref_t read_reference;
static tai_hook_ref_t write_reference;
/* The device of the volume whose folder is being read, NULL if not known. */
static SceVfsVnode *volatile watched_device;
/* The one that the storage thread itself used last. */
static SceVfsVnode *volatile used_device;

static volatile uint32_t beats[COUNTERS];
static observer observers[CPUS + 1]; /* the last one is the timer's */
static int timer_running;
static SceRtcTick restored_alarm;
static int restored_mode;

/* Also while it is not known yet. */
static int battery_is_low(void)
{
    return !kscePowerIsPowerOnline() &&
        kscePowerGetBatteryLifePercent() < MIN_BATTERY_PERCENT;
}

/* When the system's own alarm is due, and its mode. Never too early: both
 * clocks may be anywhere in their half second. */
static uint32_t system_alarm_delay(SceRtcTick *system, int *mode)
{
    SceRtcTick now;
    uint64_t delay;

    *mode = 0;
    if (ksceRtcGetAlarmTick(system, mode) < 0)
        system->tick = 0;
    if (!system->tick || ksceRtcGetCurrentTick(&now) < 0)
        return VITACOMPANION_NO_ALARM;
    if (system->tick <= now.tick)
        return 0;
    delay = (system->tick - now.tick) / HALF_SECOND_US + 2;
    return delay < VITACOMPANION_NO_ALARM ?
        (uint32_t)delay : VITACOMPANION_NO_ALARM;
}

/* The alarm of the system may be due first. It has to go off on time, and then
 * stay due until the system changes it, as it would without us. */
static int push_alarm(void)
{
    SceRtcTick system;
    int mode;
    uint32_t delay = system_alarm_delay(&system, &mode);

    return vitacompanion_syscon_set_alarm(
        delay < ALARM_HALF_SECONDS ? delay : ALARM_HALF_SECONDS, 0);
}

/* Not with ksceRtcSetAlarmTick: SceShell may be setting another alarm right
 * now, and SceRtc would forget that one. */
static void restore_alarm(void)
{
    uint32_t delay = system_alarm_delay(&restored_alarm, &restored_mode);

    vitacompanion_syscon_set_alarm(delay, restored_mode);
}

/* SceRtc tells Syscon first, and only then remembers the new alarm. */
static void restore_changed_alarm(void)
{
    SceRtcTick system;
    int mode = 0;

    if (ksceRtcGetAlarmTick(&system, &mode) >= 0 &&
        (system.tick != restored_alarm.tick || mode != restored_mode))
        restore_alarm();
}

/* Never returns at once for long, whatever goes wrong with the flag: these
 * threads have a higher priority than almost everything else. */
static void wait_for(SceUID flag, unsigned int mode, SceUInt timeout)
{
    uint64_t start = (uint64_t)ksceKernelGetSystemTimeWide();

    if (ksceKernelWaitEventFlag(flag, 1, mode, NULL, &timeout) < 0 &&
        (uint64_t)ksceKernelGetSystemTimeWide() - start < HALF_SECOND_US)
        ksceKernelDelayThread(HALF_SECOND_US);
}

/* Puts the system's alarm back, when nothing will replace it anymore. */
static void disarm(void)
{
    restore_alarm();
    ksceKernelDelayThread(10 * 1000);
    restore_changed_alarm();
}

static int alarm_thread(SceSize size, void *argument)
{
    int armed = 1;

    (void)size;
    (void)argument;

    while (active & VITACOMPANION_RECOVER_FREEZE)
    {
        ksceKernelLockMutex(mutex, 1, NULL);
        if (suspending)
            armed = 0;
        else if (!battery_is_low())
        {
            alarm_failed = push_alarm() < 0;
            armed = 1;
        }
        else if (armed)
        {
            disarm();
            armed = 0;
        }
        ksceKernelUnlockMutex(mutex, 1);
        wait_for(alarm_flag, SCE_EVENT_WAITOR | SCE_EVENT_WAITCLEAR,
            ALARM_PERIOD_US);
    }

    ksceKernelLockMutex(mutex, 1, NULL);
    if (!suspending && armed)
        disarm();
    ksceKernelUnlockMutex(mutex, 1);
    return 0;
}

static int power_event(int resume, int event, void *argument, void *option)
{
    (void)argument;
    (void)option;

    if (!resume && event == EVENT_SUSPEND_FIRST)
    {
        ksceKernelLockMutex(mutex, 1, NULL);
        suspending = 1;
        if (active & VITACOMPANION_RECOVER_FREEZE)
            restore_alarm();
        ksceKernelUnlockMutex(mutex, 1);
    }
    else if (!resume && event == EVENT_SUSPEND_IDLE)
    {
        if (active & VITACOMPANION_RECOVER_FREEZE)
            restore_changed_alarm();
    }
    else if (resume == 1 && event == EVENT_RESUME_START)
    {
        ++session;
        suspending = 0;
        ksceKernelSetEventFlag(alarm_flag, 1);
    }
    return 0;
}

static int storage_is_counted(void)
{
    return read_hook >= 0 && write_hook >= 0 && watched_device;
}

static void restart_or_panic(unsigned int missed)
{
    static const SceKernelDebugInfo info = {
        .func = "vitacompanion", .file = "recover.c"};

    if (missed >= CHECKS_BEFORE_RESET + CHECKS_BEFORE_PANIC)
        ksceKernelPanic(&info, __builtin_return_address(0));
    /* Not a panic at first: a kernel crash may stop the console for good. */
    if (missed >= CHECKS_BEFORE_RESET)
        vitacompanion_syscon_cold_reset();
}

/* Also runs in an interrupt. */
static void check_counters(observer *own)
{
    uint64_t now = (uint64_t)ksceKernelGetSystemTimeWide();
    unsigned int most = 0;
    unsigned int missed;
    int i;

    if (suspending || own->session != session || !own->checked_us)
    {
        memset(own->missed, 0, sizeof(own->missed));
        own->session = session;
        own->checked_us = now;
        return;
    }
    /* A timer that is late catches up with one call after another. */
    if (now - own->checked_us < CHECK_PERIOD_US / 2)
        return;
    own->checked_us = now;

    /* The battery cannot be asked in an interrupt, and the threads still run
     * when only the storage is stuck. */
    if (own == &observers[CPUS] || battery_is_low())
        own->beats[STORAGE] = beats[STORAGE] - 1;

    for (i = 0; i < COUNTERS; ++i)
    {
        uint32_t count = beats[i];

        if (count != own->beats[i])
            own->missed[i] = 0;
        else
            ++own->missed[i];
        own->beats[i] = count;
        missed = own->missed[i];
        if (i == STORAGE && !storage_is_counted())
            missed -= missed < UNCOUNTED_STORAGE_MORE_CHECKS ?
                missed : UNCOUNTED_STORAGE_MORE_CHECKS;
        if (missed > most)
            most = missed;
    }
    restart_or_panic(most);
}

static int set_if(int *value, int from, int to)
{
    return __atomic_compare_exchange_n(value, &from, to, 0, __ATOMIC_SEQ_CST,
        __ATOMIC_SEQ_CST);
}

/* There is no function to cancel a timer on 3.60: it ends by itself, unless
 * it is wanted again by then. */
static SceUInt32 timer_handler(void *argument)
{
    (void)argument;

    if (!(active & VITACOMPANION_RECOVER_CRASH))
    {
        __atomic_store_n(&timer_running, 0, __ATOMIC_SEQ_CST);
        if (!(active & VITACOMPANION_RECOVER_CRASH) ||
            !set_if(&timer_running, 0, 1))
            return 0;
    }
    check_counters(&observers[CPUS]);
    return CHECK_PERIOD_US;
}

static int watch_thread(SceSize size, void *argument)
{
    int cpu = *(const int *)argument;

    (void)size;
    /* From here and not from the caller, which runs in SceShell's process. */
    if (cpu == 0 && set_if(&timer_running, 0, 1))
    {
        timer_failed = ksceKernelRegisterTimer("vitacompanion_watch",
            CHECK_PERIOD_US, timer_handler, NULL) < 0;
        if (timer_failed)
            __atomic_store_n(&timer_running, 0, __ATOMIC_SEQ_CST);
    }

    while (active & VITACOMPANION_RECOVER_CRASH)
    {
        ++beats[cpu];
        check_counters(&observers[cpu]);
        wait_for(stop_flag, SCE_EVENT_WAITOR, CHECK_PERIOD_US);
    }
    return 0;
}

static void count_storage(void)
{
    __atomic_fetch_add(&beats[STORAGE], 1, __ATOMIC_RELAXED);
}

/* SceShell writes to another volume every few seconds, also when this one is
 * stuck. One that fails is not progress: it may be tried again forever. */
static void transfer_ended(SceVfsVnode *device, int result)
{
    if (ksceKernelGetThreadId() == storage_thread_id)
        used_device = device;
    else if (result >= 0 && device == watched_device)
        count_storage();
}

/* All that exFAT does with a device, whatever it is, goes through these two.
 *
 * taiHEN only gives the reference after it has changed the function, and another
 * CPU may call it in between: the storage is busy while the console starts. */
static int device_read(SceVfsVnode *device, SceVfsFile *file, void *data,
    SceSize size, SceOff offset, SceSize *done)
{
    tai_hook_ref_t hook = __atomic_load_n(&read_reference, __ATOMIC_ACQUIRE);
    int result = hook ?
        TAI_CONTINUE(int, hook, device, file, data, size, offset, done) :
        ksceVopPread(device, file, data, size, offset, done);

    transfer_ended(device, result);
    return result;
}

static int device_write(SceVfsVnode *device, SceVfsFile *file,
    const void *data, SceSize size, SceOff offset, SceSize *done)
{
    tai_hook_ref_t hook = __atomic_load_n(&write_reference, __ATOMIC_ACQUIRE);
    int result = hook ?
        TAI_CONTINUE(int, hook, device, file, data, size, offset, done) :
        ksceVopPwrite(device, file, data, size, offset, done);

    transfer_ended(device, result);
    return result;
}

/* They stay until the module is unloaded: a read that is stuck is still in one. */
static void hook_storage(void)
{
    if (read_hook < 0)
        read_hook = taiHookFunctionImportForKernel(KERNEL_PID,
            &read_reference, "SceExfatfs", IO_LIBRARY_NID, DEVICE_READ_NID,
            device_read);
    if (write_hook < 0)
        write_hook = taiHookFunctionImportForKernel(KERNEL_PID,
            &write_reference, "SceExfatfs", IO_LIBRARY_NID, DEVICE_WRITE_NID,
            device_write);
}

/* An operation that is stuck keeps the lock of its volume, which this takes as
 * well. An error is an answer: there may be no memory card. The first entry of
 * the folder always comes from the device, which tells which one it is. */
static SceVfsVnode *read_folder(const char *name, SceVfsVnode *device)
{
    static SceIoDirent entry;
    SceUID folder;

    used_device = NULL;
    watched_device = device;
    folder = ksceIoDopen(name);
    if (folder >= 0)
    {
        ksceIoDread(folder, &entry);
        ksceIoDclose(folder);
    }
    return used_device;
}

static int storage_thread(SceSize size, void *argument)
{
    static const char *const folders[VOLUMES] = {"ux0:/", "ur0:/"};
    SceVfsVnode *devices[VOLUMES] = {NULL, NULL};
    unsigned int known = session;
    unsigned int i;

    (void)size;
    (void)argument;
    while (active & VITACOMPANION_RECOVER_CRASH)
    {
        /* Another card may have been put in meanwhile. */
        if (known != session)
            memset(devices, 0, sizeof(devices));
        known = session;
        for (i = 0; i < VOLUMES; ++i)
            devices[i] = read_folder(folders[i], devices[i]);
        count_storage();
        wait_for(stop_flag, SCE_EVENT_WAITOR, CHECK_PERIOD_US);
    }
    return 0;
}

/* In development mode, ScePower's restart can leave the console off. */
static void restart_in_development_mode(void)
{
    static const char *const devices[] = {
        "ux0:", "ur0:", "ud0:", "uma0:", "imc0:", "xmc0:", "vd0:", "tm0:"};
    unsigned int i;

    for (i = 0; i < sizeof(devices) / sizeof(devices[0]); ++i)
        ksceIoSync(devices[i], 0);
    if (vitacompanion_syscon_cold_reset() >= 0)
        ksceKernelDelayThread(5 * 1000 * 1000);
}

/* SceAppMgr only asks for this when SceShell is gone. */
static int shell_gone(void)
{
    if (!(active & VITACOMPANION_RECOVER_CRASH) || battery_is_low())
        return TAI_CONTINUE(int, shell_reference);
    if (ksceKernelCheckDipsw(DEVELOPMENT_MODE_SWITCH))
        restart_in_development_mode();
    return kscePowerRequestColdReset();
}

/* SceShell turns the console off again if the alarm turned it on. */
static unsigned int get_wakeup_factor(void)
{
    unsigned int factor = TAI_CONTINUE(unsigned int, factor_reference);

    if ((factor & FACTOR_MASK) == FACTOR_ALARM)
        factor = (factor & ~(unsigned int)FACTOR_MASK) | FACTOR_POWER_BUTTON;
    return factor;
}

static int is_loaded(const char *name)
{
    tai_module_info_t info;

    info.size = sizeof(info);
    return taiGetModuleInfoForKernel(KERNEL_PID, name, &info) >= 0;
}

static void end_thread(SceUID *thread)
{
    SceUInt timeout = THREAD_END_TIMEOUT_US;

    if (*thread < 0)
        return;
    if (ksceKernelWaitThreadEnd(*thread, NULL, &timeout) >= 0)
        ksceKernelDeleteThread(*thread);
    *thread = -1;
}

static int start_thread(SceUID *thread, const char *name,
    int (*entry)(SceSize, void *), int priority, SceSize stack_size,
    int cpu_mask, int argument)
{
    int result;

    *thread = ksceKernelCreateThread(name, entry, priority, stack_size, 0,
        cpu_mask, NULL);
    if (*thread < 0)
        return *thread;
    result = ksceKernelStartThread(*thread, sizeof(argument), &argument);
    if (result < 0)
    {
        ksceKernelDeleteThread(*thread);
        *thread = -1;
    }
    return result;
}

static int set_up(void)
{
    if (mutex < 0)
        mutex = ksceKernelCreateMutex("vitacompanion_recover", 0, 0, NULL);
    if (mutex < 0)
        return mutex;
    if (alarm_flag < 0)
        alarm_flag = ksceKernelCreateEventFlag("vitacompanion_alarm", 0, 0,
            NULL);
    if (alarm_flag < 0)
        return alarm_flag;
    if (stop_flag < 0)
        stop_flag = ksceKernelCreateEventFlag("vitacompanion_watch",
            SCE_EVENT_WAITMULTIPLE, 0, NULL); /* one thread per CPU */
    if (stop_flag < 0)
        return stop_flag;
    /* Without it, the alarm would undo every shutdown. */
    if (event_handler < 0)
        event_handler = ksceKernelRegisterSysEventHandler(
            "vitacompanion_recover", power_event, NULL);
    return event_handler < 0 ? event_handler : 0;
}

static void stop_alarm(void)
{
    active &= ~(unsigned int)VITACOMPANION_RECOVER_FREEZE;
    if (alarm_thread_id >= 0)
        ksceKernelSetEventFlag(alarm_flag, 1);
    end_thread(&alarm_thread_id);
    alarm_failed = 0;
}

static int start_alarm(void)
{
    int result;

    if (!syscon_stock_wake_mask((uint32_t)ksceSysconGetHardwareInfo()))
        return VITACOMPANION_RECOVER_ERROR_MODEL;
    result = set_up();
    if (result < 0)
        return result;
    active |= VITACOMPANION_RECOVER_FREEZE;
    result = start_thread(&alarm_thread_id, "vitacompanion_alarm",
        alarm_thread, PRIORITY, STACK_SIZE, 0, 0);
    if (result < 0)
        active &= ~(unsigned int)VITACOMPANION_RECOVER_FREEZE;
    return result;
}

static void stop_watch(void)
{
    int cpu;

    active &= ~(unsigned int)VITACOMPANION_RECOVER_CRASH;
    if (stop_flag >= 0)
        ksceKernelSetEventFlag(stop_flag, 1);
    for (cpu = 0; cpu < CPUS; ++cpu)
        end_thread(&watch_thread_ids[cpu]);
    end_thread(&storage_thread_id);
    if (shell_hook >= 0)
        taiHookReleaseForKernel(shell_hook, shell_reference);
    shell_hook = -1;
    timer_failed = 0;
}

static int start_watch(void)
{
    int cpu;
    int result = set_up();

    if (result < 0)
        return result;
    /* It has the same hook, and a restart of its own. */
    if (!is_loaded("retail_cp"))
    {
        shell_hook = taiHookFunctionImportForKernel(KERNEL_PID,
            &shell_reference, "SceAppMgr", POWER_LIBRARY_NID,
            REQUEST_STANDBY_NID, shell_gone);
        if (shell_hook < 0)
            return shell_hook;
    }
    hook_storage();
    ksceKernelClearEventFlag(stop_flag, ~1U);
    memset(observers, 0, sizeof(observers));
    active |= VITACOMPANION_RECOVER_CRASH;
    for (cpu = 0; cpu < CPUS && result >= 0; ++cpu)
        result = start_thread(&watch_thread_ids[cpu], "vitacompanion_watch",
            watch_thread, PRIORITY, STACK_SIZE, 0x10000 << cpu, cpu);
    if (result >= 0)
        result = start_thread(&storage_thread_id, "vitacompanion_storage",
            storage_thread, STORAGE_PRIORITY, STORAGE_STACK_SIZE, 0, 0);
    if (result < 0)
        stop_watch();
    return result;
}

static int change(unsigned int flags)
{
    int result = 0;
    int failed;

    if ((flags & VITACOMPANION_RECOVER_KEEP_ON) && factor_hook < 0)
    {
        factor_hook = taiHookFunctionImportForKernel(KERNEL_PID,
            &factor_reference, "SceVshBridge", POWER_LIBRARY_NID,
            GET_WAKEUP_FACTOR_NID, get_wakeup_factor);
        if (factor_hook < 0)
            result = factor_hook;
    }

    if (!(flags & VITACOMPANION_RECOVER_FREEZE))
        stop_alarm();
    else if (!(active & VITACOMPANION_RECOVER_FREEZE))
    {
        failed = start_alarm();
        if (failed < 0)
            result = failed;
    }

    if (!(flags & VITACOMPANION_RECOVER_CRASH))
        stop_watch();
    else if (!(active & VITACOMPANION_RECOVER_CRASH))
    {
        failed = start_watch();
        if (failed < 0)
            result = failed;
    }
    return result < 0 ? result : 0;
}

int vitacompanion_recover_set(unsigned int flags)
{
    static int entered;
    int result;

    if (flags & ~(unsigned int)(FEATURES | VITACOMPANION_RECOVER_KEEP_ON))
        return VITACOMPANION_RECOVER_ERROR_ARGUMENT;
    if (__atomic_exchange_n(&entered, 1, __ATOMIC_ACQUIRE))
        return VITACOMPANION_RECOVER_ERROR_BUSY;
    started = 1;
    result = change(flags);
    __atomic_store_n(&entered, 0, __ATOMIC_RELEASE);
    return result;
}

int vitacompanion_recover_state(void)
{
    unsigned int state = active;

    if (started)
        state |= VITACOMPANION_RECOVER_STARTED;
    if (factor_hook >= 0)
        state |= VITACOMPANION_RECOVER_KEEP_ON;
    if (shell_hook >= 0)
        state |= VITACOMPANION_RECOVER_SHELL;
    else if (is_loaded("retail_cp"))
        state |= VITACOMPANION_RECOVER_RETAIL_CP;
    if (alarm_failed)
        state |= VITACOMPANION_RECOVER_ALARM_FAILED;
    if (timer_failed)
        state |= VITACOMPANION_RECOVER_TIMER_FAILED;
    if (storage_thread_id >= 0)
        state |= VITACOMPANION_RECOVER_STORAGE;
    if (battery_is_low())
        state |= VITACOMPANION_RECOVER_LOW_BATTERY;
    return (int)state;
}

void vitacompanion_recover_term(void)
{
    stop_alarm();
    stop_watch();
    if (factor_hook >= 0)
        taiHookReleaseForKernel(factor_hook, factor_reference);
    factor_hook = -1;
    if (read_hook >= 0)
        taiHookReleaseForKernel(read_hook, read_reference);
    if (write_hook >= 0)
        taiHookReleaseForKernel(write_hook, write_reference);
    read_hook = write_hook = -1;
    if (event_handler >= 0)
        ksceKernelUnregisterSysEventHandler(event_handler);
    event_handler = -1;
    /* The timer still has to end by itself. */
    while (__atomic_load_n(&timer_running, __ATOMIC_SEQ_CST))
        ksceKernelDelayThread(100 * 1000);
    if (alarm_flag >= 0)
        ksceKernelDeleteEventFlag(alarm_flag);
    if (stop_flag >= 0)
        ksceKernelDeleteEventFlag(stop_flag);
    if (mutex >= 0)
        ksceKernelDeleteMutex(mutex);
    alarm_flag = stop_flag = mutex = -1;
}
