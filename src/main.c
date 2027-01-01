#include "main.h"

#include <psp2/kernel/modulemgr.h>
#include <psp2/kernel/threadmgr.h>
#if ENABLE_LOGGING == 1
#include <psp2/io/fcntl.h>
#endif
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include "cmd.h"
#include "config.h"
#include "heap.h"
#include "input.h"
#include "log.h"
#include "net.h"
#include "nosleep.h"
#include "recover.h"
#include "usb.h"

extern SceUID net_thid;

volatile int run;

void __unused _start() __attribute__((weak, alias("module_start")));
int __unused module_start(SceSize argc, const void* args)
{
    int result;

    (void)argc;
    (void)args;

    /* Enough for the reserved FTP buffer (64 KiB), eight FTP clients (26 KiB),
     * the USB buffer (64 KiB) and the longest command (about 280 KiB) at the
     * same time. */
    result = heap_init(448 * 1024);
    LOG("VitaCompanion startup, heap: 0x%08X\n", result);
    if (result < 0)
        return result;

    result = config_start(usb_is_automatic());
    LOG("config_start: 0x%08X\n", result);

    result = input_start();
    if (result < 0)
    {
        LOG("input_start failed: 0x%08X\n", result);
        heap_term();
        return result;
    }

#if ENABLE_LOGGING == 1
    SceUID fd = sceIoOpen("ux0:dump/vitacompanion_log.txt", SCE_O_TRUNC | SCE_O_CREAT | SCE_O_WRONLY, 0666);
    sceIoClose(fd);
#endif
    run = 1;
    result = nosleep_start();
    if (result < 0)
    {
        LOG("nosleep_start failed: 0x%08X\n", result);
        run = 0;
        input_end();
        heap_term();
        return result;
    }
    result = net_start();
    if (result < 0)
    {
        LOG("net_start failed: 0x%08X\n", result);
        run = 0;
        nosleep_end();
        input_end();
        heap_term();
        return result;
    }

    result = usb_start();
    LOG("usb_start: 0x%08X\n", result);

    /* Before SceShell looks at why the console was turned on. */
    result = recover_start();
    LOG("recover_start: 0x%08X\n", result);

    LOG("VitaCompanion worker started\n");
    return SCE_KERNEL_START_SUCCESS;
}

int __unused module_stop(SceSize argc, const void* args)
{
    (void)argc;
    (void)args;

    run = 0;
    sceKernelWaitThreadEnd(net_thid, NULL, NULL);

    recover_end();
    usb_end();
    net_end();
    nosleep_end();
    input_end();
    heap_term();

    return SCE_KERNEL_STOP_SUCCESS;
}
