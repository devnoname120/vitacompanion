"""Loading and unloading plugins: kernel/module.c and src/plugin.c."""
import unittest

from test_command_features import compile_and_run

KERNEL_STUB = r"""
    #pragma once
    #include <stddef.h>
    #include <stdint.h>
    #include <string.h>

    typedef int SceUID;
    typedef unsigned int SceSize;
    typedef uint32_t SceUInt32;
    typedef uintptr_t tai_hook_ref_t;
    typedef struct { size_t size; SceUID modid; } tai_module_info_t;

    #define KERNEL_PID 0x10005
    #define TAI_ANY_LIBRARY 0xFFFFFFFF
    #define SCE_KERNEL_START_NO_RESIDENT 1
    #define SCE_KERNEL_ERROR_MODULEMGR_START_FAILED 0x8002D000
    #define SCE_KERNEL_ERROR_MODULEMGR_STOP_FAIL 0x8002D001
    #define SCE_KERNEL_ERROR_MODULEMGR_IN_USE 0x8002D002
    #define SCE_KERNEL_ERROR_MODULEMGR_NO_MOD 0x8002D011
    #define SCE_KERNEL_ERROR_MODULEMGR_INVALID_PROCESS_UID 0x8002D017
    #define ENTER_SYSCALL(state) ((void)(state = 0))
    #define EXIT_SYSCALL(state) ((void)(state))
    #define TAI_CONTINUE(type, reference, ...) \
        ((void)(reference), (type)original_start(__VA_ARGS__))

    int original_start(SceUID pid);
    int ksceKernelLoadStartModule(const char *, SceSize, void *, int, void *,
        int *);
    int ksceKernelLoadStartModuleForPid(SceUID, const char *, SceSize, void *,
        int, void *, int *);
    int ksceKernelStopUnloadModule(SceUID, SceSize, void *, int, void *,
        int *);
    int ksceKernelStopUnloadModuleForPid(SceUID, SceUID, SceSize, void *, int,
        void *, int *);
    int ksceKernelStrncpyFromUser(char *, const char *, SceSize);
    int ksceKernelCopyToUser(void *, const void *, SceSize);
    SceUID kscePUIDtoGUID(SceUID, SceUID);
    SceUID ksceKernelGetProcessId(void);
    SceUID ksceKernelCreateThread(const char *, int (*)(SceSize, void *), int,
        SceSize, int, int, void *);
    int ksceKernelStartThread(SceUID, SceSize, void *);
    int ksceKernelWaitThreadEnd(SceUID, int *, SceUInt32 *);
    int ksceKernelDeleteThread(SceUID);
    SceUID ksceKernelCreateMutex(const char *, int, int, void *);
    int ksceKernelLockMutex(SceUID, int, void *);
    int ksceKernelUnlockMutex(SceUID, int);
    int ksceKernelDeleteMutex(SceUID);
    int taiGetModuleInfoForKernel(SceUID, const char *, tai_module_info_t *);
    SceUID taiHookFunctionImportForKernel(SceUID, tai_hook_ref_t *,
        const char *, uint32_t, uint32_t, const void *);
    SceUID taiHookFunctionExportForKernel(SceUID, tai_hook_ref_t *,
        const char *, uint32_t, uint32_t, const void *);
    int taiHookReleaseForKernel(SceUID, tai_hook_ref_t);
"""

KERNEL_TEST = r"""
    #include <vitacompanion_kernel.h>
    #include "module.h"
    #include "stub.h"
    #include <stdio.h>
    #include <stdlib.h>

    #define SHELL 0x20001
    #define APP 0x20003
    /* The UID that a process sees is not the global one. */
    #define LOCAL 0x1000
    #define CHECK(condition) do { if (!(condition)) { \
        printf("line %d: %s\n", __LINE__, #condition); exit(1); } } while (0)

    static struct { SceUID pid, uid; const char *name, *path; int client,
        stop_result; } modules[] = {
        {KERNEL_PID, 0x101, "vitacompanion_kernel", "ur0:k.skprx", 0, 0},
        {KERNEL_PID, 0x103, "simple", "ur0:simple.skprx", 0, 0},
        {KERNEL_PID, 0x105, "used", "ur0:used.skprx", 0x203, 0},
        {KERNEL_PID, 0x107, "refuses", "ur0:r.skprx", 0,
            (int)SCE_KERNEL_ERROR_MODULEMGR_STOP_FAIL},
        {KERNEL_PID, 0x109, "late", "ur0:l.skprx", 0,
            (int)SCE_KERNEL_ERROR_MODULEMGR_IN_USE},
        {SHELL, 0x201, "vitacompanion", "ur0:v.suprx", 0, 0},
        {SHELL, 0x203, "themes", "ur0:tai/file.suprx", 0, 0},
        {APP, 0x205, "themes", "ur0:tai/file.suprx", 0, 0},
    };
    #define COUNT (int)(sizeof(modules) / sizeof(modules[0]))

    static int firmware_360 = 1, hook_fails, hooks, hang, copies;
    static int stopped, stop_hooks, loaded_pid, load_result = 0x301;
    static int load_status, loads;
    static char loaded_path[256];
    static int (*thread)(SceSize, void *);
    static int threads;
    static int (*process_hook)(SceUID);

    static int find(SceUID uid)
    {
        int i;

        for (i = 0; i < COUNT; ++i)
            if (modules[i].uid == uid)
                return i;
        return -1;
    }
    SceUID kscePUIDtoGUID(SceUID pid, SceUID uid)
    {
        CHECK(pid != KERNEL_PID);
        return uid >= LOCAL ? uid - LOCAL : -1;
    }
    int taiGetModuleInfoForKernel(SceUID pid, const char *name,
        tai_module_info_t *info)
    {
        int i;

        CHECK(info->size == sizeof(*info));
        for (i = 0; i < COUNT; ++i)
            if (modules[i].pid == pid && !strcmp(modules[i].name, name))
            {
                info->modid = modules[i].uid + (pid == KERNEL_PID ? 0 : LOCAL);
                return 0;
            }
        return -1;
    }
    static int get_libraries(SceUID pid, SceUID module, SceUID *list,
        SceSize *count)
    {
        CHECK(*count == 16);
        list[0] = 0x900; /* nobody uses this one */
        list[1] = module + (pid == KERNEL_PID ? 0 : -LOCAL);
        *count = 2;
        return 0;
    }
    static int get_clients(SceUID pid, SceUID library, SceUID *list,
        SceSize *count, SceSize skip)
    {
        int i = find(library);

        (void)pid;
        CHECK(skip == 0 && *count == 1);
        *count = 0;
        if (i >= 0 && modules[i].client)
            list[(*count)++] = modules[i].client;
        return 0;
    }
    static int get_path(SceUID module, char *output, SceSize size)
    {
        int i = find(module);

        if (i < 0)
            return -1;
        strncpy(output, modules[i].path, size);
        return 0;
    }
    int module_get_export_func(SceUID pid, const char *name, uint32_t library,
        uint32_t nid, uintptr_t *function)
    {
        CHECK(pid == KERNEL_PID && !strcmp(name, "SceKernelModulemgr"));
        CHECK(library == TAI_ANY_LIBRARY);
        if (nid == (firmware_360 ? 0x619925F1 : 0x7E3F9F55))
            *function = (uintptr_t)get_libraries;
        else if (nid == (firmware_360 ? 0x3B93CF88 : 0xAAF6E971))
            *function = (uintptr_t)get_clients;
        else if (nid == (firmware_360 ? 0x779A1025 : 0x79E761B5))
            *function = (uintptr_t)get_path;
        else
            return -1;
        return 0;
    }
    SceUID taiHookFunctionImportForKernel(SceUID pid, tai_hook_ref_t *ref,
        const char *name, uint32_t library, uint32_t nid, const void *function)
    {
        int (*allow)(void) = (int (*)(void))(uintptr_t)function;

        CHECK(pid == KERNEL_PID && !strcmp(name, "SceKernelModulemgr"));
        CHECK(library == 0x11F9B314 && nid == 0xBBA13D9C && allow() == 1);
        *ref = 1;
        if (hook_fails)
            return -1;
        hooks++;
        return 1;
    }
    SceUID taiHookFunctionExportForKernel(SceUID pid, tai_hook_ref_t *ref,
        const char *name, uint32_t library, uint32_t nid, const void *function)
    {
        CHECK(pid == KERNEL_PID && !strcmp(name, "SceKernelModulemgr"));
        CHECK(library == TAI_ANY_LIBRARY);
        if (nid != (firmware_360 ? 0x432DCC7A : 0x998C7AE9))
            return -1;
        *ref = 2;
        CHECK(!process_hook);
        process_hook = (int (*)(SceUID))(uintptr_t)function;
        return 2;
    }
    int taiHookReleaseForKernel(SceUID uid, tai_hook_ref_t ref)
    {
        CHECK((int)ref == uid);
        if (uid == 1)
            hooks--;
        else
            process_hook = NULL;
        return 0;
    }
    int original_start(SceUID pid) { return pid + 1; }
    static int stop(SceUID pid, SceUID uid)
    {
        int i = find(uid);

        stop_hooks = hooks;
        if (i < 0)
            return (int)SCE_KERNEL_ERROR_MODULEMGR_NO_MOD;
        if (modules[i].pid != pid)
            return (int)SCE_KERNEL_ERROR_MODULEMGR_INVALID_PROCESS_UID;
        stopped = uid;
        return modules[i].stop_result;
    }
    int ksceKernelStopUnloadModule(SceUID uid, SceSize size, void *args,
        int flags, void *option, int *status)
    {
        CHECK(!size && !args && !flags && !option && status);
        return stop(KERNEL_PID, uid);
    }
    int ksceKernelStopUnloadModuleForPid(SceUID pid, SceUID uid, SceSize size,
        void *args, int flags, void *option, int *status)
    {
        CHECK(pid != KERNEL_PID && !size && !args && !flags && !option &&
            status);
        return stop(pid, uid);
    }
    int ksceKernelLoadStartModuleForPid(SceUID pid, const char *path,
        SceSize size, void *args, int flags, void *option, int *status)
    {
        CHECK(!size && !args && !flags && !option);
        loads++;
        loaded_pid = pid;
        strcpy(loaded_path, path);
        if (status)
            *status = load_status;
        return load_result;
    }
    int ksceKernelLoadStartModule(const char *path, SceSize size, void *args,
        int flags, void *option, int *status)
    {
        return ksceKernelLoadStartModuleForPid(KERNEL_PID, path, size, args,
            flags, option, status);
    }
    int ksceKernelStrncpyFromUser(char *to, const char *from, SceSize size)
    {
        strncpy(to, from, size);
        return (int)strlen(from);
    }
    int ksceKernelCopyToUser(void *to, const void *from, SceSize size)
    {
        copies++;
        memcpy(to, from, size);
        return 0;
    }
    SceUID ksceKernelGetProcessId(void) { return SHELL; }
    SceUID ksceKernelCreateThread(const char *name, int (*entry)(SceSize,
        void *), int priority, SceSize stack, int attributes, int affinity,
        void *option)
    {
        (void)name; (void)priority; (void)attributes; (void)affinity;
        (void)option;
        CHECK(stack >= 0x2000 && threads == 0);
        thread = entry;
        threads++;
        return 0x401;
    }
    int ksceKernelStartThread(SceUID id, SceSize size, void *args)
    {
        CHECK(id == 0x401);
        if (!hang)
            thread(size, args);
        return 0;
    }
    int ksceKernelWaitThreadEnd(SceUID id, int *status, SceUInt32 *timeout)
    {
        (void)status;
        CHECK(id == 0x401 && timeout && *timeout);
        return hang ? -1 : 0;
    }
    int ksceKernelDeleteThread(SceUID id)
    {
        CHECK(id == 0x401 && threads == 1);
        threads--;
        return 0;
    }
    static int locked;
    SceUID ksceKernelCreateMutex(const char *n, int a, int c, void *o)
    { (void)n; (void)a; (void)c; (void)o; return 0x501; }
    int ksceKernelLockMutex(SceUID id, int count, void *timeout)
    { (void)timeout; CHECK(id == 0x501 && count == 1 && !locked++); return 0; }
    int ksceKernelUnlockMutex(SceUID id, int count)
    { CHECK(id == 0x501 && count == 1 && locked--); return 0; }
    int ksceKernelDeleteMutex(SceUID id) { CHECK(id == 0x501); return 0; }

    static char user[VITACOMPANION_MODULE_USER_SIZE];
    static int unload(int pid, const char *module)
    {
        int result;

        stopped = 0;
        stop_hooks = -1;
        memset(user, 0, sizeof(user));
        result = vitaCompanionKernelUnloadModule(pid, module, user);
        CHECK(hooks == 0 && threads == hang);
        return result;
    }

    static void test_unload(void)
    {
        CHECK(unload(KERNEL_PID, "simple") == 0);
        CHECK(stopped == 0x103 && stop_hooks == 1);
        CHECK(unload(KERNEL_PID, "0x103") == 0 && stopped == 0x103);
        /* Without the hook a module with no syscalls still unloads. */
        hook_fails = 1;
        CHECK(unload(KERNEL_PID, "simple") == 0 && stop_hooks == 0);
        CHECK(unload(KERNEL_PID, "late") == VITACOMPANION_MODULE_ERROR_IN_USE);
        hook_fails = 0;
        CHECK(unload(KERNEL_PID, "late") ==
            VITACOMPANION_MODULE_ERROR_STOPPED);

        /* Found before its module_stop runs, and named. */
        CHECK(unload(KERNEL_PID, "used") == VITACOMPANION_MODULE_ERROR_IN_USE);
        CHECK(!stopped && !strcmp(user, "ur0:tai/file.suprx"));
        CHECK(unload(KERNEL_PID, "refuses") ==
            VITACOMPANION_MODULE_ERROR_REFUSED);

        /* The global UID is what the kernel wants. */
        CHECK(unload(0, "themes") == 0 && stopped == 0x203 && !stop_hooks);
        CHECK(unload(APP, "themes") == 0 && stopped == 0x205);
        CHECK(unload(APP, "0x205") == 0 && stopped == 0x205);

        CHECK(unload(KERNEL_PID, "themes") ==
            VITACOMPANION_MODULE_ERROR_NOT_FOUND);
        CHECK(unload(0, "0x205") == VITACOMPANION_MODULE_ERROR_NOT_FOUND);
        CHECK(unload(0, "0x") == VITACOMPANION_MODULE_ERROR_NOT_FOUND);
        CHECK(unload(0, "0x1ffffffff") == VITACOMPANION_MODULE_ERROR_NOT_FOUND);
        CHECK(!stopped);
    }
    static void test_protection(void)
    {
        static const char *const names[] = {"vitacompanion",
            "vitacompanion_kernel", "0x101", "0x201"};
        int i;

        for (i = 0; i < 4; ++i)
        {
            CHECK(unload(i == 2 ? KERNEL_PID : 0, names[i]) ==
                VITACOMPANION_MODULE_ERROR_PROTECTED);
            CHECK(!stopped);
        }
        CHECK(unload(KERNEL_PID, "vitacompanion") ==
            VITACOMPANION_MODULE_ERROR_PROTECTED);
    }
    static void test_load(void)
    {
        char path[300];

        CHECK(vitaCompanionKernelLoadModule(KERNEL_PID, "ur0:a") == 0x301);
        CHECK(loaded_pid == KERNEL_PID && !strcmp(loaded_path, "ur0:a"));
        CHECK(vitaCompanionKernelLoadModule(0, "ur0:b") == 0x301);
        CHECK(loaded_pid == SHELL && !strcmp(loaded_path, "ur0:b"));
        load_status = SCE_KERNEL_START_NO_RESIDENT;
        CHECK(vitaCompanionKernelLoadModule(APP, "ur0:b") == 0);
        load_status = 0;
        load_result = (int)SCE_KERNEL_ERROR_MODULEMGR_START_FAILED;
        CHECK(vitaCompanionKernelLoadModule(APP, "ur0:b") ==
            VITACOMPANION_MODULE_ERROR_START);
        load_result = 0x301;
        memset(path, 'a', sizeof(path));
        path[sizeof(path) - 1] = '\0';
        loads = 0;
        CHECK(vitaCompanionKernelLoadModule(0, path) < 0 && loads == 0);
        CHECK(threads == 0);
    }
    static void test_timeout(void)
    {
        hang = 1;
        CHECK(vitaCompanionKernelLoadModule(APP, "ur0:slow") ==
            VITACOMPANION_MODULE_ERROR_TIMEOUT);
        CHECK(unload(0, "themes") == VITACOMPANION_MODULE_ERROR_BUSY);
        /* It ends with what it was asked for, and frees the way. */
        thread(0, NULL);
        CHECK(!strcmp(loaded_path, "ur0:slow"));
        hang = 0;
        CHECK(unload(0, "themes") == 0);
    }
    static void test_autoload(void)
    {
        char path[] = "ur0:tai/0.suprx";
        int i;

        CHECK(vitaCompanionKernelAutoloadModule("themes", 0) == 0);
        CHECK(!process_hook); /* nothing is hooked before it is needed */
        CHECK(vitaCompanionKernelAutoloadModule("ur0:tai/file.suprx", 1) == 0);
        CHECK(vitaCompanionKernelAutoloadModule("ur0:tai/file.suprx", 1) == 0);
        loads = 0;
        CHECK(process_hook(0x20007) == 0x20008);
        CHECK(loads == 1 && loaded_pid == 0x20007);
        CHECK(!strcmp(loaded_path, "ur0:tai/file.suprx"));

        /* By the name of the module, whose file has another name. */
        CHECK(vitaCompanionKernelAutoloadModule("other", 0) == 0);
        CHECK(vitaCompanionKernelAutoloadModule("themes", 0) == 1);
        CHECK(process_hook(0x20007) == 0x20008 && loads == 1);
        /* By UID, and by the file if it is not loaded here. */
        CHECK(vitaCompanionKernelAutoloadModule("ur0:tai/file.suprx", 1) == 0);
        CHECK(vitaCompanionKernelAutoloadModule("0x203", 0) == 1);
        CHECK(vitaCompanionKernelAutoloadModule("ur0:tai/new.suprx", 1) == 0);
        CHECK(vitaCompanionKernelAutoloadModule("ne", 0) == 0);
        CHECK(vitaCompanionKernelAutoloadModule("new", 0) == 1);

        for (i = 0; i < 9; ++i)
        {
            path[8] = (char)('0' + i);
            CHECK(vitaCompanionKernelAutoloadModule(path, 1) ==
                (i < 8 ? 0 : VITACOMPANION_MODULE_ERROR_FULL));
        }
        CHECK(process_hook(0x20007) == 0x20008 && loads == 9 && !locked);
        vitacompanion_module_term();
        CHECK(!process_hook);
    }

    int main(void)
    {
        for (firmware_360 = 1; firmware_360 >= 0; --firmware_360)
        {
            test_unload();
            test_protection();
        }
        test_load();
        test_timeout();
        firmware_360 = FIRMWARE_360;
        test_autoload();
        return 0;
    }
"""

COMMAND_TEST = r"""
    #include "cmd_definitions.h"
    #include <vitacompanion_kernel.h>
    #include <stdio.h>
    #include <stdlib.h>
    #include <taihen.h>
    #include <vitasdk.h>

    #define CHECK(condition) do { if (!(condition)) { \
        printf("line %d: %s\n%s\n", __LINE__, #condition, response); \
        exit(1); } } while (0)

    static char response[65536];
    static char calls[1024];
    static int unload_result[4], load_result[4], autoloaded;
    static int apps = 2;

    static int index_of(int pid)
    {
        return pid == KERNEL_PID ? 3 : pid == 0 ? 0 : pid - 100;
    }
    static void record(const char *what, int pid, const char *text)
    {
        size_t used = strlen(calls);

        snprintf(calls + used, sizeof(calls) - used, "%s %d %s;", what,
            index_of(pid), text);
    }
    int vitaCompanionKernelLoadModule(int pid, const char *path)
    {
        record("load", pid, path);
        return load_result[index_of(pid)];
    }
    int vitaCompanionKernelUnloadModule(int pid, const char *module,
        char *user)
    {
        int result = unload_result[index_of(pid)];

        record("unload", pid, module);
        if (user && result == VITACOMPANION_MODULE_ERROR_IN_USE)
            strcpy(user, "ur0:tai/other.suprx");
        return result;
    }
    int vitaCompanionKernelAutoloadModule(const char *module, int enable)
    {
        int result = enable ? 0 : autoloaded;

        record(enable ? "auto" : "forget", 0, module);
        autoloaded = enable;
        return result;
    }
    int sceIoGetstat(const char *path, SceIoStat *stat)
    {
        (void)stat;
        return strcmp(path, "ur0:missing") ? 0 : -1;
    }
    int sceKernelGetProcessId(void) { return 99; }
    int sceAppMgrGetRunningAppIdListForShell(SceInt32 *ids, int count)
    {
        int i;

        CHECK(count == 20);
        for (i = 0; i < apps; ++i)
            ids[i] = i;
        ids[apps] = 50; /* SceShell itself */
        return apps + 1;
    }
    SceUID sceAppMgrGetProcessIdByAppIdForShell(SceInt32 id)
    {
        return id == 50 ? 99 : 101 + id;
    }
    int sceAppMgrGetIdByName(SceUID *pid, const char *name)
    {
        if (strcmp(name, "GAME00001"))
            return -1;
        *pid = 101;
        return 0;
    }

    static bool run(const char *line, const char *expected_calls)
    {
        char copy[256];
        char *args[8];
        size_t count = 0;

        strcpy(copy, line);
        for (args[0] = strtok(copy, " "); args[count];
            args[count] = strtok(NULL, " "))
            count++;
        memset(response, 0, sizeof(response));
        calls[0] = '\0';
        if (validate_plugin(args, count, response))
            cmd_plugin(args, count, response);
        CHECK(response[0]);
        return !strcmp(calls, expected_calls);
    }
    static bool answers(const char *text) { return !strcmp(response, text); }
    static void reset(int unload_code, int load_code)
    {
        int i;

        for (i = 0; i < 4; ++i)
        {
            unload_result[i] = unload_code;
            load_result[i] = load_code;
        }
    }

    int main(void)
    {
        reset(0, 0xABC);
        CHECK(run("kmod load ur0:a", "load 3 ur0:a;"));
        CHECK(answers("Loaded and started, UID 0xABC.\n"));
        CHECK(run("kmod unload a", "unload 3 a;"));
        CHECK(answers("Stopped and unloaded.\n"));
        CHECK(run("kmod reload a ur0:a", "unload 3 a;load 3 ur0:a;"));
        CHECK(answers("Reloaded and started, UID 0xABC.\n"));
        CHECK(run("umod load ur0:a", "load 0 ur0:a;"));
        CHECK(run("umod load ur0:a GAME00001", "load 1 ur0:a;"));
        CHECK(run("umod unload a GAME00001", "unload 1 a;"));
        CHECK(run("umod load ur0:a OTHER0001", ""));
        CHECK(answers("Error: The app is not running.\n"));

        CHECK(run("kmod start ur0:a", ""));
        CHECK(run("kmod load ur0:a GAME00001", ""));
        CHECK(run("kmod load ur0:a all", ""));
        CHECK(run("kmod reload a", ""));
        CHECK(run("umod reload a ur0:a all more", ""));
        CHECK(answers("Error: Incorrect number of arguments.\n"));

        /* Nothing is unloaded if the new file is not there. */
        CHECK(run("kmod reload a ur0:missing", ""));
        CHECK(run("umod reload a ur0:missing", ""));
        CHECK(answers("Error: Cannot find the file of the plugin.\n"));

        CHECK(run("umod load ur0:a all",
            "load 0 ur0:a;load 1 ur0:a;load 2 ur0:a;auto 0 ur0:a;"));
        CHECK(answers("Loaded and started in 3 processes.\n"
            "New apps will load it too, until a reboot.\n"));

        /* Everywhere unless told otherwise, and only where it was. */
        unload_result[1] = VITACOMPANION_MODULE_ERROR_NOT_FOUND;
        CHECK(run("umod reload a ur0:b", "forget 0 a;unload 0 a;load 0 ur0:b;"
            "unload 1 a;unload 2 a;load 2 ur0:b;auto 0 ur0:b;"));
        CHECK(answers("Reloaded in 2 processes.\n"
            "New apps will load the new one.\n"));
        CHECK(run("umod unload a all",
            "forget 0 a;unload 0 a;unload 1 a;unload 2 a;"));
        CHECK(answers("Stopped and unloaded from 2 processes.\n"
            "New apps will no longer load it.\n"));
        unload_result[2] = VITACOMPANION_MODULE_ERROR_NOT_FOUND;
        CHECK(run("umod unload a",
            "forget 0 a;unload 0 a;unload 1 a;unload 2 a;"));
        CHECK(answers("Stopped and unloaded from 1 process.\n"));
        reset(VITACOMPANION_MODULE_ERROR_NOT_FOUND, 1);
        run("umod unload a", "");
        CHECK(answers("Error: No such plugin is loaded.\n"));
        autoloaded = 1;
        run("umod unload a", "");
        CHECK(answers("New apps will no longer load it.\n"));

        /* One failure does not stop the others, except a timeout. */
        reset(0, 1);
        unload_result[0] = VITACOMPANION_MODULE_ERROR_IN_USE;
        run("umod unload a", "");
        CHECK(answers("Error: The plugin is in use by ur0:tai/other.suprx. "
            "Close it, or reboot.\nStopped and unloaded from 2 processes.\n"));
        unload_result[1] = VITACOMPANION_MODULE_ERROR_TIMEOUT;
        CHECK(run("umod unload a", "forget 0 a;unload 0 a;unload 1 a;"));
        CHECK(!strncmp(response, "Error: The plugin takes too long.", 33));

        reset(VITACOMPANION_MODULE_ERROR_REFUSED, 1);
        CHECK(run("kmod reload a ur0:a", "unload 3 a;"));
        CHECK(answers("Error: The plugin refused to unload. Reboot to remove "
            "it.\n"));
        reset(0, VITACOMPANION_MODULE_ERROR_START);
        run("kmod reload a ur0:a", "");
        CHECK(answers("Error: The plugin failed to start.\n"
            "The old one was unloaded.\n"));
        CHECK(run("umod load ur0:a all",
            "load 0 ur0:a;load 1 ur0:a;load 2 ur0:a;"));
        reset(0, 0);
        run("kmod load ur0:a", "");
        CHECK(answers("Started. It has already unloaded itself.\n"));
        return 0;
    }
"""


class PluginTests(unittest.TestCase):
    def run_kernel(self, firmware_360):
        stub = '#include "stub.h"\n'
        compile_and_run(
            KERNEL_TEST, ("kernel/module.c",),
            headers={
                "stub.h": KERNEL_STUB,
                "taihen.h": stub,
                "psp2/kernel/error.h": stub,
                "psp2kern/kernel/cpu.h": stub,
                "psp2kern/kernel/modulemgr.h": stub,
                "psp2kern/kernel/sysmem/data_transfers.h": stub,
                "psp2kern/kernel/sysmem/uid_puid.h": stub,
                "psp2kern/kernel/threadmgr.h": stub,
            },
            include_dirs=("kernel",),
            extra_cflags=("-D_POSIX_C_SOURCE=200809L",
                          f"-DFIRMWARE_360={int(firmware_360)}"),
        )

    def test_kernel_on_3_60(self):
        self.run_kernel(True)

    def test_kernel_since_3_63(self):
        self.run_kernel(False)

    def test_commands(self):
        compile_and_run(
            COMMAND_TEST, ("src/plugin.c",),
            headers={
                "taihen.h": "#pragma once\n#define KERNEL_PID 0x10005\n",
                "vitasdk.h": """
                    #pragma once
                    #include <stdint.h>
                    #include <string.h>
                    typedef int SceUID;
                    typedef int32_t SceInt32;
                    typedef struct { int size; } SceIoStat;
                    int sceIoGetstat(const char *path, SceIoStat *stat);
                    int sceKernelGetProcessId(void);
                    int sceAppMgrGetRunningAppIdListForShell(SceInt32 *ids,
                        int count);
                    SceUID sceAppMgrGetProcessIdByAppIdForShell(SceInt32 id);
                    int sceAppMgrGetIdByName(SceUID *pid, const char *name);
                """,
            },
        )


if __name__ == "__main__":
    unittest.main()
