/* Makes the system give up on the Wi-Fi: disconnects it again and again for 15
 * seconds, as the settings of the console do. Then writes every change of its
 * state to ux0:data/vctest_wifi.txt, until it is connected or 60 seconds have
 * passed, and in that case asks for the connection itself. Loaded into SceShell
 * with `umod load`. Compare `config wifi system` and `config wifi reconnect`. */
#include <psp2/io/fcntl.h>
#include <psp2/kernel/modulemgr.h>
#include <psp2/kernel/threadmgr.h>
#include <psp2/net/net.h>
#include <stdint.h>
#include <taihen.h>

#define NETCTL_LIBRARY_NID 0xC6083AE1
#define NET_INTERNAL_LIBRARY_NID 0x9E8A69FD
#define LOG_FILE "ux0:data/vctest_wifi.txt"
#define CONNECTED 3

static uintptr_t find(const char *module, uint32_t library, uint32_t function)
{
    uintptr_t address = 0;

    taiGetModuleExportFunc(module, library, function, &address);
    return address;
}

/* "12 3": at 12 seconds, state 3. */
static void log_state(SceUID file, int seconds, int state)
{
    char line[] = {(char)('0' + seconds / 10 % 10), (char)('0' + seconds % 10),
        ' ', (char)(state < 0 ? '-' : '0' + state), '\n'};

    if (file >= 0)
        sceIoWrite(file, line, sizeof(line));
}

static int test(SceSize size, void *argument)
{
    int (*disconnect)(void) = (int (*)(void))find("SceLibNetCtl",
        NETCTL_LIBRARY_NID, 0xDD96DA85);
    int (*get_state)(int *) = (int (*)(int *))find("SceLibNetCtl",
        NETCTL_LIBRARY_NID, 0x6D26AC68);
    int (*request)(int, int) = (int (*)(int, int))find("SceNet",
        NET_INTERNAL_LIBRARY_NID, 0x93F2FF08);
    SceUID file = sceIoOpen(LOG_FILE, SCE_O_WRONLY | SCE_O_CREAT | SCE_O_TRUNC,
        0666);
    int last = -2;
    int state = -1;
    int i;

    (void)size;
    (void)argument;
    sceKernelDelayThread(3 * 1000 * 1000);
    if (!disconnect || !get_state || !request)
        return 0;
    for (i = 0; i < 30; ++i)
    {
        disconnect();
        sceKernelDelayThread(500 * 1000);
    }
    for (i = 0; i < 60 && state != CONNECTED; ++i)
    {
        if (get_state(&state) < 0)
            state = -1;
        if (state != last)
            log_state(file, i, state);
        last = state;
        sceKernelDelayThread(1000 * 1000);
    }
    if (state != CONNECTED)
    {
        int net = sceNetSocket("vctest_wifi", SCE_NET_AF_INET,
            SCE_NET_SOCK_DGRAM, 0);

        if (file >= 0)
            sceIoWrite(file, "gave up\n", 8);
        request(net, 0x80);
        sceNetSocketClose(net);
    }
    if (file >= 0)
        sceIoClose(file);
    return 0;
}

int module_start(SceSize size, const void *arguments)
{
    SceUID thread = sceKernelCreateThread("vctest_wifi", test, 0x40, 0x2000, 0,
        0, NULL);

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
