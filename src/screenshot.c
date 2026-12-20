#include "screenshot.h"
#include "screenshot_resolve.h"

#include <psp2/kernel/modulemgr.h>
#include <stdint.h>
#include <string.h>
#include <taihen.h>

int screenshot_request(void)
{
    tai_module_info_t module;
    SceKernelModuleInfo info;
    uint32_t offset;
    uintptr_t base;
    int result;

    memset(&module, 0, sizeof(module));
    module.size = sizeof(module);
    result = taiGetModuleInfo("SceShell", &module);
    if (result < 0)
        return result;

    memset(&info, 0, sizeof(info));
    info.size = sizeof(info);
    result = sceKernelGetModuleInfo(module.modid, &info);
    if (result < 0)
        return result;

    base = (uintptr_t)info.segments[0].vaddr;
    offset = screenshot_find_request((const uint8_t *)base,
        info.segments[0].memsz, (uint32_t)base);
    if (offset == UINT32_MAX)
        return -1;

    /* The native request is asynchronous and returns no capture result. */
    ((void (*)(void *))((base + offset) | 1u))(NULL);
    return 0;
}
