/*
 * About the storage check of `config restart_on_crash`, see the test plan in
 * docs/auto-power-on.md. Built once per test:
 *
 * TEST_BLOCK    from 5 seconds after it is loaded, and for 100 seconds, no
 *               read or write of the memory card (or SD2Vita) ends. It then
 *               reads FILE until that waits, with the lock of the volume. FILE
 *               has to be there, larger than what the system keeps in memory
 * TEST_LATENCY  opens the same folders as the check, and writes the slowest
 *               time so far to LOG
 */
#include <psp2kern/io/dirent.h>
#include <psp2kern/io/fcntl.h>
#include <psp2kern/kernel/modulemgr.h>
#include <psp2kern/kernel/sysclib.h>
#include <psp2kern/kernel/threadmgr.h>
#include <stdint.h>
#include <taihen.h>

#define FILE "ux0:data/vctest_block.bin"
#define LOG "ux0:data/vctest_latency.txt"
#define START_DELAY_US (5 * 1000 * 1000)
#define BLOCK_US (100 * 1000 * 1000)

#ifdef TEST_BLOCK

#define MSIF_LIBRARY_NID 0xB706084A
#define SDIF_LIBRARY_NID 0x96D306FA

static volatile int64_t blocked_until;
static tai_hook_ref_t references[4];

static void block(void)
{
    while (ksceKernelGetSystemTimeWide() < blocked_until)
        ksceKernelDelayThread(100 * 1000);
}

static int card_read(int sector, void *buffer, int count)
{
    block();
    return TAI_CONTINUE(int, references[0], sector, buffer, count);
}

static int card_write(int sector, const void *buffer, int count)
{
    block();
    return TAI_CONTINUE(int, references[1], sector, buffer, count);
}

static int sd_read(void *context, int sector, void *buffer, int count)
{
    block();
    return TAI_CONTINUE(int, references[2], context, sector, buffer, count);
}

static int sd_write(void *context, int sector, const void *buffer, int count)
{
    block();
    return TAI_CONTINUE(int, references[3], context, sector, buffer, count);
}

static int test(SceSize size, void *argument)
{
    static char buffer[0x1000];
    SceUID file;

    (void)size;
    (void)argument;
    ksceKernelDelayThread(START_DELAY_US);
    ksceIoSync("ux0:", 0);
    ksceIoSync("ur0:", 0);
    file = ksceIoOpen(FILE, SCE_O_RDONLY, 0);
    if (file < 0)
        return file;
    blocked_until = ksceKernelGetSystemTimeWide() + BLOCK_US;
    while (ksceIoRead(file, buffer, sizeof(buffer)) > 0)
        ;
    ksceIoClose(file);
    return 0;
}

static int prepare(void)
{
    static const struct
    {
        uint32_t library, function;
        const void *hook;
    } hooks[] = {
        {MSIF_LIBRARY_NID, 0x58654AA3, card_read},
        {MSIF_LIBRARY_NID, 0x329035EF, card_write},
        {SDIF_LIBRARY_NID, 0xB9593652, sd_read},
        {SDIF_LIBRARY_NID, 0xE0781171, sd_write},
    };
    unsigned int i;
    int result = 0;

    for (i = 0; i < sizeof(hooks) / sizeof(hooks[0]) && result >= 0; ++i)
        result = taiHookFunctionImportForKernel(KERNEL_PID, &references[i],
            "SceSdstor", hooks[i].library, hooks[i].function, hooks[i].hook);
    return result;
}

#else

static int prepare(void)
{
    return 0;
}

static void save(const unsigned int *slowest, unsigned int rounds)
{
    char line[128];
    SceUID file = ksceIoOpen(LOG, SCE_O_WRONLY | SCE_O_CREAT | SCE_O_TRUNC, 0666);

    if (file < 0)
        return;
    snprintf(line, sizeof(line), "ux0 %u us (last result 0x%08X), ur0 %u us (0x%08X), %u rounds\n",
        slowest[0], slowest[2], slowest[1], slowest[3], rounds);
    ksceIoWrite(file, line, strlen(line));
    ksceIoClose(file);
}

static int test(SceSize size, void *argument)
{
    static const char *const folders[] = {"ux0:/", "ur0:/"};
    unsigned int slowest[4] = {0, 0, 0, 0};
    unsigned int rounds;
    unsigned int i;

    (void)size;
    (void)argument;
    for (rounds = 1;; ++rounds)
    {
        for (i = 0; i < 2; ++i)
        {
            int64_t start = ksceKernelGetSystemTimeWide();
            SceUID folder = ksceIoDopen(folders[i]);
            unsigned int time;

            if (folder >= 0)
                ksceIoDclose(folder);
            time = (unsigned int)(ksceKernelGetSystemTimeWide() - start);
            slowest[2 + i] = (unsigned int)folder;
            if (time > slowest[i])
                slowest[i] = time;
        }
        if (rounds % 25 == 0)
            save(slowest, rounds);
        ksceKernelDelayThread(200 * 1000);
    }
    return 0;
}

#endif

int module_start(SceSize size, const void *arguments)
{
    SceUID thread;

    (void)size;
    (void)arguments;
    if (prepare() < 0)
        return SCE_KERNEL_START_FAILED;
    /* The priority and the stack of the check. */
    thread = ksceKernelCreateThread("vctest", test, 0x30, 0x4000, 0, 0, NULL);
    return thread < 0 || ksceKernelStartThread(thread, 0, NULL) < 0 ?
        SCE_KERNEL_START_FAILED : SCE_KERNEL_START_SUCCESS;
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
