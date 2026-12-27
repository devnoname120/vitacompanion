/*
 * Loads and unloads plugins, in the kernel or in a process.
 *
 * The kernel calls the module_start and module_stop of a kernel plugin on the
 * thread that asks for it, so this is done in a thread with a stack of its own.
 * Those of a user plugin run in its process, which may be suspended: the caller
 * stops waiting after a while, and the thread finishes when it can.
 */
#include <vitacompanion_kernel.h>

#include "module.h"

#include <psp2/kernel/error.h>
#include <psp2kern/kernel/cpu.h>
#include <psp2kern/kernel/modulemgr.h>
#include <psp2kern/kernel/sysmem/data_transfers.h>
#include <psp2kern/kernel/sysmem/uid_puid.h>
#include <psp2kern/kernel/threadmgr.h>
#include <stdint.h>
#include <string.h>
#include <taihen.h>

#ifndef VITACOMPANION_USER_MODULE
#define VITACOMPANION_USER_MODULE "vitacompanion"
#endif

#define MODULEMGR "SceKernelModulemgr"
#define ACMGR_LIBRARY_NID 0x11F9B314
#define ACMGR_IS_DEVELOPMENT_MODE_NID 0xBBA13D9C
#define STACK_SIZE 0x4000
#define TIMEOUT_US (10 * 1000 * 1000)
#define MAX_LIBRARIES 16
#define MAX_AUTOLOAD 8
#define PATH_SIZE 256

int module_get_export_func(SceUID pid, const char *module_name,
    uint32_t library_nid, uint32_t function_nid, uintptr_t *function);

typedef int (*library_list_function)(SceUID pid, SceUID module,
    SceUID *libraries, SceSize *count);
typedef int (*client_list_function)(SceUID pid, SceUID library,
    SceUID *modules, SceSize *count, SceSize skip);
typedef int (*module_path_function)(SceUID module, char *output,
    SceSize size);

static int entered;            /* a caller is using what follows */
static SceUID thread_id = -1;  /* still there after a timeout */
static struct
{
    int unload;
    SceUID pid;
    char module[PATH_SIZE];    /* path, name or UID */
    char user[VITACOMPANION_MODULE_USER_SIZE];
    int result;
} request;

/* Loaded into every process that starts, until the next reboot. */
static char autoload[MAX_AUTOLOAD][PATH_SIZE];
static SceUID autoload_mutex = -1;
static SceUID start_hook = -1;
static tai_hook_ref_t start_reference;

/* The functions of SceModulemgrForKernel have other NIDs since 3.63. */
static uintptr_t find_function(uint32_t nid_360, uint32_t nid_363)
{
    uintptr_t function;

    if (module_get_export_func(KERNEL_PID, MODULEMGR, TAI_ANY_LIBRARY,
            nid_360, &function) >= 0 ||
        module_get_export_func(KERNEL_PID, MODULEMGR, TAI_ANY_LIBRARY,
            nid_363, &function) >= 0)
        return function;
    return 0;
}

/* The modules of a process are listed by a UID of that process. */
static SceUID global_uid(SceUID pid, SceUID uid)
{
    return pid == KERNEL_PID ? uid : kscePUIDtoGUID(pid, uid);
}

static SceUID find_listed(SceUID pid, const char *name)
{
    tai_module_info_t info;

    info.size = sizeof(info);
    if (taiGetModuleInfoForKernel(pid, name, &info) < 0)
        return -1;
    return info.modid;
}

static SceUID parse_uid(const char *text)
{
    uint32_t uid = 0;

    if (text[0] != '0' || text[1] != 'x' || !text[2])
        return -1;
    for (text += 2; *text; ++text)
    {
        uint32_t digit;

        if (*text >= '0' && *text <= '9')
            digit = *text - '0';
        else if ((*text | 0x20) >= 'a' && (*text | 0x20) <= 'f')
            digit = (*text | 0x20) - 'a' + 10;
        else
            return -1;
        if (uid >> 28)
            return -1;
        uid = uid << 4 | digit;
    }
    return (SceUID)uid;
}

/* This module and the one that calls it cannot unload themselves. */
static int is_protected(SceUID pid, const char *name, SceUID uid)
{
    static const char *const names[] = {
        VITACOMPANION_KERNEL_MODULE_NAME, VITACOMPANION_USER_MODULE};
    unsigned int i;

    for (i = 0; i < 2; ++i)
    {
        SceUID listed;

        if (!strcmp(name, names[i]))
            return 1;
        listed = find_listed(pid, names[i]);
        if (listed >= 0 && uid >= 0 && global_uid(pid, listed) == uid)
            return 1;
    }
    return 0;
}

/*
 * The kernel only looks for the users of a module after its module_stop, which
 * leaves it loaded but not working. Look before, and tell which one it is.
 */
static int has_user(SceUID pid, SceUID listed, char *path, SceSize size)
{
    library_list_function get_libraries =
        (library_list_function)find_function(0x619925F1, 0x7E3F9F55);
    client_list_function get_clients =
        (client_list_function)find_function(0x3B93CF88, 0xAAF6E971);
    module_path_function get_path =
        (module_path_function)find_function(0x779A1025, 0x79E761B5);
    SceUID libraries[MAX_LIBRARIES];
    SceSize count = MAX_LIBRARIES;
    SceSize i;

    if (!get_libraries || !get_clients ||
        get_libraries(pid, listed, libraries, &count) < 0)
        return 0;
    for (i = 0; i < count && i < MAX_LIBRARIES; ++i)
    {
        SceUID client;
        SceSize clients = 1;

        if (get_clients(pid, libraries[i], &client, &clients, 0) < 0 ||
            clients == 0)
            continue;
        client = global_uid(pid, client);
        if (!get_path || client < 0 || get_path(client, path, size) < 0)
            path[0] = '\0';
        path[size - 1] = '\0';
        return 1;
    }
    return 0;
}

static int allow(void)
{
    return 1;
}

static int unload(void)
{
    SceUID pid = request.pid;
    SceUID uid = parse_uid(request.module);
    SceUID listed = uid;
    SceUID hook = -1;
    tai_hook_ref_t reference;
    int status = 0;
    int result;

    if (uid < 0)
    {
        listed = find_listed(pid, request.module);
        uid = listed < 0 ? -1 : global_uid(pid, listed);
    }
    if (is_protected(pid, request.module, uid))
        return VITACOMPANION_MODULE_ERROR_PROTECTED;
    if (uid < 0)
        return VITACOMPANION_MODULE_ERROR_NOT_FOUND;
    /* With the global UID of a user module there is no way to ask. */
    if ((pid == KERNEL_PID || listed != uid) &&
        has_user(pid, listed, request.user, sizeof(request.user)))
        return VITACOMPANION_MODULE_ERROR_IN_USE;

    if (pid != KERNEL_PID)
        result = ksceKernelStopUnloadModuleForPid(pid, uid, 0, NULL, 0, NULL,
            &status);
    else
    {
        /* The kernel refuses to stop a module that exports syscalls, except
         * in development mode. */
        hook = taiHookFunctionImportForKernel(KERNEL_PID, &reference,
            MODULEMGR, ACMGR_LIBRARY_NID, ACMGR_IS_DEVELOPMENT_MODE_NID,
            allow);
        result = ksceKernelStopUnloadModule(uid, 0, NULL, 0, NULL, &status);
        if (hook >= 0)
            taiHookReleaseForKernel(hook, reference);
    }

    switch ((unsigned int)result)
    {
    case SCE_KERNEL_ERROR_MODULEMGR_STOP_FAIL:
        return VITACOMPANION_MODULE_ERROR_REFUSED;
    case SCE_KERNEL_ERROR_MODULEMGR_IN_USE:
        /* Without the hook this is said before module_stop. */
        return pid == KERNEL_PID && hook < 0 ?
            VITACOMPANION_MODULE_ERROR_IN_USE :
            VITACOMPANION_MODULE_ERROR_STOPPED;
    case SCE_KERNEL_ERROR_MODULEMGR_NO_MOD:
    case SCE_KERNEL_ERROR_MODULEMGR_INVALID_PROCESS_UID:
        return VITACOMPANION_MODULE_ERROR_NOT_FOUND;
    default:
        return result;
    }
}

static int load(void)
{
    int status = 0;
    int result = request.pid == KERNEL_PID ?
        ksceKernelLoadStartModule(request.module, 0, NULL, 0, NULL, &status) :
        ksceKernelLoadStartModuleForPid(request.pid, request.module, 0, NULL,
            0, NULL, &status);

    if (result == (int)SCE_KERNEL_ERROR_MODULEMGR_START_FAILED)
        return VITACOMPANION_MODULE_ERROR_START;
    /* It did its work in module_start and is already unloaded. */
    if (result >= 0 && status == SCE_KERNEL_START_NO_RESIDENT)
        return 0;
    return result;
}

/* taiHEN loads the plugins of its configuration at the same point. */
static int start_process(SceUID pid)
{
    int result = TAI_CONTINUE(int, start_reference, pid);
    int i;

    for (i = 0; i < MAX_AUTOLOAD; ++i)
    {
        char path[PATH_SIZE];

        ksceKernelLockMutex(autoload_mutex, 1, NULL);
        memcpy(path, autoload[i], sizeof(path));
        ksceKernelUnlockMutex(autoload_mutex, 1);
        if (path[0])
            ksceKernelLoadStartModuleForPid(pid, path, 0, NULL, 0, NULL,
                NULL);
    }
    return result;
}

/* The mutex and the hook stay once they were needed. */
static int prepare_autoload(void)
{
    if (autoload_mutex < 0)
        autoload_mutex = ksceKernelCreateMutex("vitacompanion_autoload", 0, 0,
            NULL);
    if (autoload_mutex < 0)
        return autoload_mutex;
    if (start_hook < 0)
        start_hook = taiHookFunctionExportForKernel(KERNEL_PID,
            &start_reference, MODULEMGR, TAI_ANY_LIBRARY, 0x432DCC7A,
            start_process);
    if (start_hook < 0) /* since 3.63 */
        start_hook = taiHookFunctionExportForKernel(KERNEL_PID,
            &start_reference, MODULEMGR, TAI_ANY_LIBRARY, 0x998C7AE9,
            start_process);
    return start_hook < 0 ? start_hook : 0;
}

/* path is a buffer of PATH_SIZE. */
static int add_autoload(const char *path)
{
    int slot = -1;
    int result = prepare_autoload();
    int i;

    if (result < 0)
        return result;
    ksceKernelLockMutex(autoload_mutex, 1, NULL);
    for (i = MAX_AUTOLOAD - 1; i >= 0; --i)
    {
        if (!strcmp(autoload[i], path))
            break;
        if (!autoload[i][0])
            slot = i;
    }
    if (i < 0 && slot >= 0)
        memcpy(autoload[slot], path, PATH_SIZE);
    ksceKernelUnlockMutex(autoload_mutex, 1);
    return i < 0 && slot < 0 ? VITACOMPANION_MODULE_ERROR_FULL : 0;
}

/* Is it the name of this file, without its extension? */
static int is_file_name(const char *path, const char *name)
{
    size_t length = strlen(name);
    const char *file = path;

    for (; *path; ++path)
        if (*path == '/' || *path == ':')
            file = path + 1;
    return !strncmp(file, name, length) &&
        (file[length] == '.' || !file[length]);
}

/* The list has paths: ask for that of the module in the calling process. */
static int remove_autoload(const char *module)
{
    module_path_function get_path =
        (module_path_function)find_function(0x779A1025, 0x79E761B5);
    SceUID pid = ksceKernelGetProcessId();
    SceUID uid = parse_uid(module);
    char path[PATH_SIZE];
    int removed = 0;
    int i;

    if (autoload_mutex < 0)
        return 0;
    if (uid < 0)
    {
        uid = find_listed(pid, module);
        if (uid >= 0)
            uid = global_uid(pid, uid);
    }
    path[0] = '\0';
    if (uid >= 0 && get_path && get_path(uid, path, sizeof(path)) < 0)
        path[0] = '\0';
    path[sizeof(path) - 1] = '\0';

    ksceKernelLockMutex(autoload_mutex, 1, NULL);
    for (i = 0; i < MAX_AUTOLOAD; ++i)
        if (autoload[i][0] && (!strcmp(autoload[i], path) ||
                is_file_name(autoload[i], module)))
        {
            autoload[i][0] = '\0';
            removed = 1;
        }
    ksceKernelUnlockMutex(autoload_mutex, 1);
    return removed;
}

static int module_thread(SceSize args, void *argp)
{
    (void)args;
    (void)argp;
    request.result = request.unload ? unload() : load();
    return 0;
}

/* Waits for the thread, and forgets it once it has ended. */
static int thread_ended(SceUInt32 timeout_us)
{
    if (thread_id >= 0)
    {
        if (ksceKernelWaitThreadEnd(thread_id, NULL, &timeout_us) < 0)
            return 0;
        ksceKernelDeleteThread(thread_id);
        thread_id = -1;
    }
    return 1;
}

static int copy_module(char *output, const char *module)
{
    int result = ksceKernelStrncpyFromUser(output, module, PATH_SIZE);

    if (result < 0)
        return result;
    return output[PATH_SIZE - 1] ? VITACOMPANION_MODULE_ERROR_NOT_FOUND : 0;
}

static int run(int unload_module, SceUID pid, const char *module,
    char *user)
{
    int result;

    if (__atomic_exchange_n(&entered, 1, __ATOMIC_ACQUIRE))
        return VITACOMPANION_MODULE_ERROR_BUSY;
    result = VITACOMPANION_MODULE_ERROR_BUSY;
    if (!thread_ended(1000))
        goto done;

    memset(&request, 0, sizeof(request));
    request.unload = unload_module;
    request.pid = pid ? pid : ksceKernelGetProcessId();
    result = copy_module(request.module, module);
    if (result < 0)
        goto done;

    result = ksceKernelCreateThread("vitacompanion_module", module_thread,
        0x40, STACK_SIZE, 0, 0, NULL);
    if (result < 0)
        goto done;
    thread_id = result;
    result = ksceKernelStartThread(thread_id, 0, NULL);
    if (result < 0)
    {
        ksceKernelDeleteThread(thread_id);
        thread_id = -1;
        goto done;
    }
    if (!thread_ended(TIMEOUT_US))
    {
        result = VITACOMPANION_MODULE_ERROR_TIMEOUT;
        goto done;
    }
    result = request.result;
    if (user && result == VITACOMPANION_MODULE_ERROR_IN_USE)
        ksceKernelCopyToUser(user, request.user, sizeof(request.user));
done:
    __atomic_store_n(&entered, 0, __ATOMIC_RELEASE);
    return result;
}

/* pid is KERNEL_PID for the kernel, and 0 for the process that calls. */
int vitaCompanionKernelLoadModule(int pid, const char *file)
{
    uint32_t state;
    int result;

    ENTER_SYSCALL(state);
    result = run(0, pid, file, NULL);
    EXIT_SYSCALL(state);
    return result;
}

/* module is a name, or a UID that starts with 0x. */
int vitaCompanionKernelUnloadModule(int pid, const char *module, char *user)
{
    uint32_t state;
    int result;

    ENTER_SYSCALL(state);
    result = run(1, pid, module, user);
    EXIT_SYSCALL(state);
    return result;
}

/* Adds a file to those that every new process loads, or removes a module. */
int vitaCompanionKernelAutoloadModule(const char *module, int enable)
{
    char copy[PATH_SIZE];
    uint32_t state;
    int result;

    ENTER_SYSCALL(state);
    memset(copy, 0, sizeof(copy));
    if (__atomic_exchange_n(&entered, 1, __ATOMIC_ACQUIRE))
        result = VITACOMPANION_MODULE_ERROR_BUSY;
    else
    {
        result = copy_module(copy, module);
        if (result >= 0)
            result = enable ? add_autoload(copy) : remove_autoload(copy);
        __atomic_store_n(&entered, 0, __ATOMIC_RELEASE);
    }
    EXIT_SYSCALL(state);
    return result;
}

void vitacompanion_module_term(void)
{
    if (start_hook >= 0)
        taiHookReleaseForKernel(start_hook, start_reference);
    start_hook = -1;
    if (autoload_mutex >= 0)
        ksceKernelDeleteMutex(autoload_mutex);
    autoload_mutex = -1;
}
