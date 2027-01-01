/* Crashes the process that it is loaded into, 5 seconds later: see the test
 * plan in docs/auto-power-on.md. `umod load` loads it into SceShell. */
#include <psp2/kernel/modulemgr.h>
#include <psp2/kernel/threadmgr.h>

static int crash(SceSize size, void *argument)
{
    unsigned int value;

    (void)size;
    (void)argument;
    sceKernelDelayThread(5 * 1000 * 1000);
    __asm__ volatile("ldr %0, [%1]" : "=r"(value) : "r"(0) : "memory");
    return (int)value;
}

int module_start(SceSize size, const void *arguments)
{
    SceUID thread = sceKernelCreateThread("vctest_shell", crash, 0x40, 0x1000,
        0, 0, NULL);

    (void)size;
    (void)arguments;
    if (thread < 0 || sceKernelStartThread(thread, 0, NULL) < 0)
        return SCE_KERNEL_START_FAILED;
    return SCE_KERNEL_START_SUCCESS;
}

int module_stop(SceSize size, const void *arguments)
{
    (void)size;
    (void)arguments;
    return SCE_KERNEL_STOP_FAIL;
}

int _start(SceSize size, const void *arguments)
    __attribute__((weak, alias("module_start")));
