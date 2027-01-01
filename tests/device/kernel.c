/*
 * Crashes the console on purpose, 5 seconds after it is loaded: see the test
 * plan in docs/auto-power-on.md. Close all apps first. Built once per test:
 *
 * TEST_FAULT   reads address 0 in the kernel
 * TEST_FREEZE  masks the interrupts of all CPUs, for good
 * TEST_STUCK   keeps all CPUs busy at the highest priority, interrupts on
 * TEST_ALARM   crashes nothing: sets Syscon's alarm 60 s ahead during the next
 *              shutdown, after everything else did what it does with the alarm
 */
#include <psp2kern/io/fcntl.h>
#include <psp2kern/kernel/modulemgr.h>
#include <psp2kern/kernel/suspend.h>
#include <psp2kern/kernel/syscon.h>
#include <psp2kern/kernel/threadmgr.h>
#include <stdint.h>
#include <string.h>

#define START_DELAY_US (5 * 1000 * 1000)
#define CPUS 4

#ifdef TEST_ALARM

#define EVENT_SUSPEND_LAST 0x200
#define ALARM_HALF_SECONDS 120

static int execute(SceSysconPacket *packet, unsigned int command,
    const void *data, unsigned int size)
{
    memset(packet, 0, sizeof(*packet));
    packet->tx[0] = (uint8_t)command;
    packet->tx[1] = (uint8_t)(command >> 8);
    packet->tx[2] = (uint8_t)(size + 1);
    if (size)
        memcpy(&packet->tx[3], data, size);
    return ksceSysconCmdExec(packet, 0);
}

static int power_event(int resume, int event, void *argument, void *option)
{
    (void)argument;
    (void)option;
    if (!resume && event == EVENT_SUSPEND_LAST)
    {
        SceSysconPacket packet;
        uint32_t clock;

        if (execute(&packet, 0x0011, NULL, 0) >= 0)
        {
            memcpy(&clock, &packet.rx[4], sizeof(clock));
            clock += ALARM_HALF_SECONDS;
            execute(&packet, 0x0082, &clock, sizeof(clock));
        }
    }
    return 0;
}

static int start(void)
{
    return ksceKernelRegisterSysEventHandler("vctest", power_event, NULL);
}

#else

static SceUID create_and_start(int (*entry)(SceSize, void *), int priority,
    int cpu_mask)
{
    SceUID thread = ksceKernelCreateThread("vctest", entry, priority, 0x1000,
        0, cpu_mask, NULL);
    int result = thread < 0 ? thread : ksceKernelStartThread(thread, 0, NULL);

    return result < 0 ? result : thread;
}

static void wait_before(void)
{
    ksceIoSync("ux0:", 0);
    ksceIoSync("ur0:", 0);
    ksceKernelDelayThread(START_DELAY_US);
}

#ifdef TEST_FAULT

static int crash(SceSize size, void *argument)
{
    uint32_t value;

    (void)size;
    (void)argument;
    wait_before();
    __asm__ volatile("ldr %0, [%1]" : "=r"(value) : "r"(0) : "memory");
    return (int)value;
}

static int start(void)
{
    return create_and_start(crash, 0x40, 0);
}

#else

static volatile int ready;

static int crash(SceSize size, void *argument)
{
    (void)size;
    (void)argument;
    wait_before();
    /* All four at once: one of them could keep another from starting. */
    __atomic_add_fetch(&ready, 1, __ATOMIC_SEQ_CST);
    while (ready < CPUS)
        ksceKernelDelayThread(1000);
#ifdef TEST_FREEZE
    ksceKernelDelayThread(100 * 1000);
    __asm__ volatile("cpsid if" : : : "memory");
#endif
    for (;;)
        __asm__ volatile("nop");
    return 0;
}

static int start(void)
{
    int result = 0;
    int cpu;

    for (cpu = 0; cpu < CPUS && result >= 0; ++cpu)
        result = create_and_start(crash, 1, 0x10000 << cpu);
    return result;
}

#endif
#endif

int module_start(SceSize size, const void *arguments)
{
    (void)size;
    (void)arguments;
    return start() < 0 ? SCE_KERNEL_START_FAILED : SCE_KERNEL_START_SUCCESS;
}

/* Only a reboot removes it. */
int module_stop(SceSize size, const void *arguments)
{
    (void)size;
    (void)arguments;
    return SCE_KERNEL_STOP_FAIL;
}

int _start(SceSize size, const void *arguments)
    __attribute__((weak, alias("module_start")));
