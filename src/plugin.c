/* kmod and umod: load and unload kernel and user plugins. */
#include "cmd_definitions.h"
#include "command_limits.h"

#include <vitacompanion_kernel.h>

#include <stdio.h>
#include <string.h>
#include <taihen.h>
#include <vitasdk.h>

#define MAX_PROCESSES 21 /* SceShell and the 20 applications of AppMgr */

static bool is_all(const char *target)
{
    return target && !strcmp(target, "all");
}

/* Arguments up to the module or path that the action needs. */
static size_t action_arguments(const char *action)
{
    if (!strcmp(action, "load") || !strcmp(action, "unload"))
        return 3;
    return !strcmp(action, "reload") ? 4 : 0;
}

static const char *get_target(char **args, size_t count)
{
    size_t expected = action_arguments(args[1]);

    return count > expected ? args[expected] : NULL;
}

bool validate_plugin(char **args, size_t count, char *response)
{
    size_t expected = action_arguments(args[1]);
    size_t optional = !strcmp(args[0], "umod");

    if (!expected)
        strcpy(response, "Error: param should be 'load', 'unload' or 'reload'\n");
    else if (count < expected || count > expected + optional)
        strcpy(response, "Error: Incorrect number of arguments.\n");
    else
        return true;
    return false;
}

static void describe_error(int result, const char *user, char *response)
{
    switch (result)
    {
    case VITACOMPANION_MODULE_ERROR_NOT_FOUND:
        strcpy(response, "Error: No such plugin is loaded.\n");
        break;
    case VITACOMPANION_MODULE_ERROR_PROTECTED:
        strcpy(response, "Error: VitaCompanion cannot unload itself.\n");
        break;
    case VITACOMPANION_MODULE_ERROR_IN_USE:
        snprintf(response, CMD_RESPONSE_MAX,
            "Error: The plugin is in use by %s. Close it, or reboot.\n",
            user[0] ? user : "another program");
        break;
    case VITACOMPANION_MODULE_ERROR_STOPPED:
        strcpy(response, "Error: The plugin is in use: it was stopped, but it "
            "stays loaded. Reboot to remove it.\n");
        break;
    case VITACOMPANION_MODULE_ERROR_REFUSED:
        strcpy(response, "Error: The plugin refused to unload. Reboot to "
            "remove it.\n");
        break;
    case VITACOMPANION_MODULE_ERROR_START:
        strcpy(response, "Error: The plugin failed to start.\n");
        break;
    case VITACOMPANION_MODULE_ERROR_BUSY:
        strcpy(response, "Error: Another plugin is still being loaded or "
            "unloaded.\n");
        break;
    case VITACOMPANION_MODULE_ERROR_TIMEOUT:
        strcpy(response, "Error: The plugin takes too long. It goes on in the "
            "background; if its app is suspended, resume it.\n");
        break;
    case VITACOMPANION_MODULE_ERROR_FULL:
        strcpy(response, "Error: Too many plugins for new apps: unload one.\n");
        break;
    default:
        snprintf(response, 32, "Error: 0x%08X\n",
            (unsigned int)result);
        break;
    }
}

/* The processes that a plugin may be in: SceShell comes first. */
static int list_processes(int *processes)
{
    SceInt32 ids[MAX_PROCESSES - 1];
    int own = sceKernelGetProcessId();
    int found = sceAppMgrGetRunningAppIdListForShell(ids, MAX_PROCESSES - 1);
    int count = 1;
    int i;

    processes[0] = 0;
    for (i = 0; i < found; ++i)
    {
        int pid = sceAppMgrGetProcessIdByAppIdForShell(ids[i]);

        if (pid > 0 && pid != own)
            processes[count++] = pid;
    }
    return count;
}

/* Of what was done in several processes, and the first error if any. */
static void describe_all(const char *what, int done, int error,
    const char *user, char *response)
{
    size_t used = 0;

    if (error)
    {
        describe_error(error, user, response);
        used = strlen(response);
    }
    if (done > 0)
        snprintf(response + used, CMD_RESPONSE_MAX - used,
            "%s %d process%s.\n", what, done, done == 1 ? "" : "es");
}

/* Into what runs now, then into what starts later. */
static void load_everywhere(const char *path, char *response)
{
    int processes[MAX_PROCESSES];
    int count = list_processes(processes);
    int error = 0;
    int done = 0;
    int i;

    for (i = 0; i < count && error != VITACOMPANION_MODULE_ERROR_TIMEOUT; ++i)
    {
        int result = vitaCompanionKernelLoadModule(processes[i], path);

        if (result >= 0)
            done++;
        else if (!error || result == VITACOMPANION_MODULE_ERROR_TIMEOUT)
            error = result;
    }
    describe_all("Loaded and started in", done, error, "", response);
    if (done > 0)
    {
        int result = vitaCompanionKernelAutoloadModule(path, 1);

        if (result >= 0)
            strcat(response, "New apps will load it too, until a reboot.\n");
        else
            describe_error(result, "", response + strlen(response));
    }
}

/* path is NULL to unload only. It is loaded again only where it was. */
static void unload_everywhere(const char *module, const char *path,
    char *response)
{
    char user[VITACOMPANION_MODULE_USER_SIZE] = "";
    int processes[MAX_PROCESSES];
    int count = list_processes(processes);
    /* First, so that an app that starts now does not load it. */
    int automatic = vitaCompanionKernelAutoloadModule(module, 0) > 0;
    int error = 0;
    int done = 0;
    int i;

    for (i = 0; i < count && error != VITACOMPANION_MODULE_ERROR_TIMEOUT; ++i)
    {
        int result = vitaCompanionKernelUnloadModule(processes[i], module,
            error ? NULL : user);

        if (result == VITACOMPANION_MODULE_ERROR_NOT_FOUND)
            continue;
        if (result >= 0 && path)
            result = vitaCompanionKernelLoadModule(processes[i], path);
        if (result >= 0)
            done++;
        else if (!error || result == VITACOMPANION_MODULE_ERROR_TIMEOUT)
            error = result;
    }
    if (!error && done == 0 && !automatic)
        error = VITACOMPANION_MODULE_ERROR_NOT_FOUND;
    describe_all(path ? "Reloaded in" : "Stopped and unloaded from", done,
        error, user, response);
    if (automatic && path)
    {
        int result = vitaCompanionKernelAutoloadModule(path, 1);

        if (result < 0)
            describe_error(result, "", response + strlen(response));
    }
    if (automatic)
        strcat(response, path ? "New apps will load the new one.\n" :
            "New apps will no longer load it.\n");
}

void cmd_plugin(char **args, size_t count, char *response)
{
    const char *target = get_target(args, count);
    const char *action = args[1];
    const char *path = NULL;
    char user[VITACOMPANION_MODULE_USER_SIZE] = "";
    bool kernel = !strcmp(args[0], "kmod");
    bool is_load = !strcmp(action, "load");
    int pid = kernel ? KERNEL_PID : 0;
    int result;

    response[0] = '\0';
    if (strcmp(action, "unload"))
    {
        SceIoStat stat;

        /* Before the old one is unloaded for nothing. */
        path = args[action_arguments(action) - 1];
        if (sceIoGetstat(path, &stat) < 0)
        {
            strcpy(response, "Error: Cannot find the file of the plugin.\n");
            return;
        }
    }
    if (is_load && is_all(target))
    {
        load_everywhere(path, response);
        return;
    }
    /* Wherever it is, unless told where. */
    if (!is_load && !kernel && (!target || is_all(target)))
    {
        unload_everywhere(args[2], path, response);
        return;
    }
    if (target && (sceAppMgrGetIdByName(&pid, target) < 0 || pid <= 0))
    {
        strcpy(response, "Error: The app is not running.\n");
        return;
    }

    if (!is_load)
    {
        result = vitaCompanionKernelUnloadModule(pid, args[2], user);
        if (result < 0)
        {
            describe_error(result, user, response);
            return;
        }
    }
    if (!path)
    {
        strcpy(response, "Stopped and unloaded.\n");
        return;
    }

    result = vitaCompanionKernelLoadModule(pid, path);
    if (result < 0)
    {
        describe_error(result, user, response);
        if (!is_load)
            strcat(response, "The old one was unloaded.\n");
    }
    else if (result == 0)
        strcpy(response, "Started. It has already unloaded itself.\n");
    else
        snprintf(response, CMD_RESPONSE_MAX, "%s and started, UID 0x%X.\n",
            is_load ? "Loaded" : "Reloaded", (unsigned int)result);
}
