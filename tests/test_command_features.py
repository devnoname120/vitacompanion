import pathlib
import re
import subprocess
import tempfile
import textwrap
import unittest


ROOT = pathlib.Path(__file__).resolve().parents[1]


def compile_and_run(source, support_sources, headers=None,
                    include_dirs=(), extra_cflags=()):
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = pathlib.Path(tmpdir)
        source_path = tmp / "test.c"
        executable_path = tmp / "test"
        source_path.write_text(textwrap.dedent(source))
        for relative_path, contents in (headers or {}).items():
            header_path = tmp / relative_path
            header_path.parent.mkdir(parents=True, exist_ok=True)
            header_path.write_text(textwrap.dedent(contents))
        subprocess.run(
            [
                "cc",
                "-std=c99",
                "-Wall",
                "-Wextra",
                "-Werror",
                *extra_cflags,
                "-I",
                str(tmp),
                "-I",
                str(ROOT / "src"),
                "-I",
                str(ROOT / "include"),
                *(item for include_dir in include_dirs
                  for item in ("-I", str(ROOT / include_dir))),
                str(source_path),
                *(str(ROOT / source_name) for source_name in support_sources),
                "-o",
                str(executable_path),
            ],
            check=True,
            cwd=ROOT,
        )
        subprocess.run([str(executable_path)], check=True, cwd=ROOT)


class CommandFeatureTests(unittest.TestCase):
    def test_help_formats_columns_without_string_width_support(self):
        compile_and_run(
            r"""
            #include "nosleep.h"
            #include "cmd_definitions.h"

            #include <stdarg.h>
            #include <stdbool.h>
            #include <stdint.h>
            #include <stdio.h>
            #include <string.h>
            #include <vitacompanion_input.h>

            #ifdef snprintf
            #undef snprintf
            #endif

            volatile int run = 1;
            volatile int net_connected = 1;

            int snprintf(char *buffer, size_t capacity,
                const char *format, ...)
            {
                const char *command;
                const char *description;
                size_t command_length;
                size_t description_length;
                size_t actual_length;
                va_list arguments;

                if (strcmp(format, "%-*s\t\t%s\n") != 0)
                    return -1;

                va_start(arguments, format);
                (void)va_arg(arguments, int);
                command = va_arg(arguments, const char *);
                description = va_arg(arguments, const char *);
                va_end(arguments);

                command_length = strlen(command);
                description_length = strlen(description);
                actual_length = command_length + 2 +
                    description_length + 1;

                if (capacity > actual_length)
                {
                    memcpy(buffer, command, command_length);
                    memcpy(buffer + command_length, "\t\t", 2);
                    memcpy(buffer + command_length + 2, description,
                        description_length);
                    buffer[actual_length - 1] = '\n';
                    buffer[actual_length] = '\0';
                }

                return (int)actual_length;
            }

            int sceAppMgrDestroyOtherApp(void) { return 0; }
            int sceAppMgrDestroyAppByName(const char *name)
            {
                (void)name;
                return 0;
            }
            int sceAppMgrGetRunningAppIdListForShell(int32_t *ids, int count)
            {
                (void)ids;
                (void)count;
                return 0;
            }
            int sceAppMgrLaunchAppByUri(int flags, const char *uri)
            {
                (void)flags;
                (void)uri;
                return 0;
            }
            int scePowerRequestDisplayOn(void) { return 0; }
            void nosleep_request_standby(void) { }
            int vitaCompanionKernelSetPanel(int on)
            {
                (void)on;
                return 0;
            }
            void cmd_plugin(char **arg_list, size_t arg_count, char *res_msg)
            {
                (void)arg_list;
                (void)arg_count;
                (void)res_msg;
            }

            bool validate_plugin(char **arg_list, size_t arg_count,
                char *res_msg)
            {
                (void)arg_list;
                (void)arg_count;
                (void)res_msg;
                return true;
            }

            void cmd_config(char **arg_list, size_t arg_count, char *res_msg)
            {
                (void)arg_list;
                (void)arg_count;
                (void)res_msg;
            }

            void cmd_syscon(char **arg_list, size_t arg_count, char *res_msg)
            {
                (void)arg_list;
                (void)arg_count;
                (void)res_msg;
            }

            bool validate_syscon(char **arg_list, size_t arg_count,
                char *res_msg)
            {
                (void)arg_list;
                (void)arg_count;
                (void)res_msg;
                return true;
            }

            void cmd_usb(char **arg_list, size_t arg_count, char *res_msg)
            {
                (void)arg_list;
                (void)arg_count;
                strcpy(res_msg, "USB stub.\n");
            }
            int sceKernelDelayThread(unsigned int delay)
            {
                (void)delay;
                return 0;
            }
            int nosleep_set_mode(nosleep_mode mode) { (void)mode; return 0; }
            nosleep_mode nosleep_get_mode(void) { return NOSLEEP_NEVER; }
            bool nosleep_parse_mode(const char *name, nosleep_mode *mode)
            {
                (void)name;
                (void)mode;
                return false;
            }
            bool input_is_ready(void) { return false; }
            int input_apply(const vitacompanion_input_action *action)
            {
                (void)action;
                return 0;
            }
            int vitacompanion_parse_press(char **arguments,
                size_t argument_count, vitacompanion_input_action *action)
            {
                (void)arguments;
                (void)argument_count;
                (void)action;
                return 0;
            }
            int vitacompanion_parse_release(char **arguments,
                size_t argument_count, vitacompanion_input_action *action)
            {
                (void)arguments;
                (void)argument_count;
                (void)action;
                return 0;
            }
            const char *vitacompanion_input_parse_error(int result)
            {
                (void)result;
                return "";
            }
            bool parse_wait_duration_ms(const char *value,
                uint32_t *duration_ms)
            {
                (void)value;
                (void)duration_ms;
                return false;
            }
            int promote_directory(const char *path)
            {
                (void)path;
                return 0;
            }
            int uninstall_title(const char *title_id)
            {
                (void)title_id;
                return 0;
            }
            int reboot_request(void) { return 0; }
            static int screenshot_result;
            static int start_result;
            static int stop_result;
            int screenshot_request(void) { return screenshot_result; }
            int record_start(void) { return start_result; }
            int record_stop(char *buffer, size_t capacity)
            {
                (void)capacity;
                strcpy(buffer, "release all; wait 10ms; release all;\n");
                return stop_result;
            }
            int version_format(char *buffer, size_t capacity)
            {
                (void)buffer;
                (void)capacity;
                return 0;
            }

            int main(void)
            {
                char response[2048] = {0};
                const char expected[] =
                    "Command   \t\tDescription\n"
                    "config    \t\tShow or change what is kept across reboots\n"
                    "help      \t\tDisplay this help screen\n"
                    "kmod      \t\tLoad, unload or reload a kernel plugin\n"
                    "launch    \t\tLaunch an app by Title ID\n"
                    "press     \t\tPress or position a synthetic input\n"
                    "promote   \t\tPromote an extracted app directory\n"
                    "quit      \t\tQuit an app by Title ID, or all apps\n"
                    "reboot    \t\tReboot the console\n"
                    "record    \t\tStart or stop input recording\n"
                    "release   \t\tRelease a synthetic input\n"
                    "screen    \t\tTurn the screen on or off: the app goes on\n"
                    "screenshot\t\tRequest a native screenshot\n"
                    "standby   \t\tPut the console in standby mode\n"
                    "syscon    \t\tRead or change the power settings of Syscon\n"
                    "umod      \t\tLoad, unload or reload a user plugin, in SceShell or an app\n"
                    "uninstall \t\tUninstall an app by Title ID\n"
                    "usb       \t\tControl the USB connection: on, off, video or status\n"
                    "version   \t\tDisplay the Vita Companion version\n"
                    "wait      \t\tWait for a duration such as 100ms or 3s\n";

                cmd_help(0, 0, response);
                if (strcmp(response, expected)) return 1;
                {
                    char *stop[] = {"record", "stop"};
                    char *start[] = {"record", "start"};
                    char *invalid[] = {"record", "invalid"};
                    const cmd_definition *definition = cmd_get_definition("record");
                    if (!definition || definition->validator(invalid, 2, response))
                        return 2;
                    cmd_record(stop, 2, response);
                    if (strcmp(response, "release all; wait 10ms; release all;\n"))
                        return 3;
                    stop_result = -2;
                    cmd_record(stop, 2, response);
                    if (strcmp(response, "Error: No recording is active.\n")) return 4;
                    cmd_record(start, 2, response);
                    if (strcmp(response, "Recording started.\n")) return 5;
                    start_result = -1;
                    cmd_record(start, 2, response);
                    if (strcmp(response, "Error: A recording is already active.\n")) return 6;
                    cmd_screenshot(0, 0, response);
                    if (strcmp(response, "Screenshot requested.\n")) return 7;
                    screenshot_result = -1;
                    cmd_screenshot(0, 0, response);
                    if (strcmp(response, "Error: Native screenshot request is unavailable.\n"))
                        return 8;
                }
                return 0;
            }
            """,
            ("src/cmd_definitions.c",),
            {
                "stdio.h": r"""
                    #ifndef TEST_STDIO_H
                    #define TEST_STDIO_H
                    #include <stddef.h>
                    int snprintf(char *buffer, size_t capacity,
                        const char *format, ...);
                    #endif
                """,
                "vitasdk.h": r"""
                    #ifndef TEST_VITASDK_H
                    #define TEST_VITASDK_H
                    #include <stdint.h>
                    typedef int32_t SceInt32;
                    int sceAppMgrDestroyOtherApp(void);
                    int sceAppMgrDestroyAppByName(const char *name);
                    int sceAppMgrGetRunningAppIdListForShell(int32_t *ids, int count);
                    int sceAppMgrLaunchAppByUri(int flags,
                        const char *uri);
                    int scePowerRequestDisplayOn(void);
                    int scePowerRequestDisplayOff(void);
                    int sceKernelDelayThread(unsigned int delay);
                    #endif
                """,
            },
            extra_cflags=(
                "-Wno-unused-parameter",
                "-fno-builtin-snprintf",
            ),
        )

    def test_reboot_uses_kernel_escalation_watchdogs(self):
        command_source = (ROOT / "src" / "cmd_definitions.c").read_text()
        reboot_start = command_source.index("void cmd_reboot")
        reboot_end = command_source.index("void cmd_screen")
        reboot_handler = command_source[reboot_start:reboot_end]
        reboot_source = (ROOT / "src" / "reboot.c").read_text()
        cmake_source = (ROOT / "CMakeLists.txt").read_text()

        self.assertIn("reboot_request();", reboot_handler)
        self.assertNotIn("scePowerRequestColdReset", reboot_source)
        self.assertNotIn("<psp2/power.h>", reboot_source)
        self.assertIn("src/reboot.c", cmake_source)
        self.assertIn("taihen_stub", cmake_source)

        compile_and_run(
            r"""
            #include "reboot.h"

            #include <psp2/kernel/threadmgr.h>
            #include <stdint.h>
            #include <string.h>

            #define SHELL_UTIL_LIBRARY_NID 0xD2B1C8AE
            #define SHELL_REQUEST_COLD_RESET_NID 0x636544FB
            #define WATCHDOG_DELAY_US (3 * 1000 * 1000)

            static SceKernelThreadEntry watchdog_entry;
            static int call_index;
            static int create_order;
            static int start_order;
            static int expect_order;
            static int resolve_order;
            static int shell_order;
            static int delay_order[2];
            static int power_event_order;
            static int syscon_order;
            static int exit_order;
            static int create_result;
            static int start_result;
            static int resolve_result;
            static int shell_result;
            static int power_event_result;
            static int syscon_result;
            static int delete_count;
            static int delay_count;
            static unsigned int delay_us[2];
            static int exit_delete_count;
            static int shell_argument;

            static int shell_request_cold_reset(int argument)
            {
                shell_order = ++call_index;
                shell_argument = argument;
                return shell_result;
            }

            static void reset_state(void)
            {
                watchdog_entry = 0;
                call_index = 0;
                create_order = 0;
                start_order = 0;
                expect_order = 0;
                resolve_order = 0;
                shell_order = 0;
                delay_order[0] = 0;
                delay_order[1] = 0;
                power_event_order = 0;
                syscon_order = 0;
                exit_order = 0;
                create_result = 7;
                start_result = 0;
                resolve_result = 0;
                shell_result = 0;
                power_event_result = -66;
                syscon_result = -77;
                delete_count = 0;
                delay_count = 0;
                delay_us[0] = 0;
                delay_us[1] = 0;
                exit_delete_count = 0;
                shell_argument = -1;
            }

            /* Writes a file: it may never return. */
            void recover_expect_reboot(void)
            {
                expect_order = ++call_index;
            }

            SceUID sceKernelCreateThread(const char *name,
                SceKernelThreadEntry entry, int priority,
                unsigned int stack_size, unsigned int attributes,
                int cpu_affinity_mask, const void *option)
            {
                (void)priority;
                (void)stack_size;
                (void)attributes;
                (void)cpu_affinity_mask;
                (void)option;
                if (strcmp(name, "vitacompanion_reboot_watchdog") != 0)
                    return -1;
                create_order = ++call_index;
                watchdog_entry = entry;
                return create_result;
            }

            int sceKernelStartThread(SceUID thread_id,
                unsigned int argument_size, const void *arguments)
            {
                (void)thread_id;
                (void)argument_size;
                (void)arguments;
                start_order = ++call_index;
                return start_result;
            }

            int sceKernelDeleteThread(SceUID thread_id)
            {
                (void)thread_id;
                ++delete_count;
                return 0;
            }

            int sceKernelDelayThread(unsigned int delay)
            {
                if (delay_count >= 2)
                    return -1;
                delay_order[delay_count] = ++call_index;
                delay_us[delay_count++] = delay;
                return 0;
            }

            int sceKernelExitDeleteThread(int status)
            {
                exit_order = ++call_index;
                ++exit_delete_count;
                return status;
            }

            int vitaCompanionKernelRequestReboot(void)
            {
                power_event_order = ++call_index;
                return power_event_result;
            }

            int vitaCompanionKernelForceReboot(void)
            {
                syscon_order = ++call_index;
                return syscon_result;
            }

            int taiGetModuleExportFunc(const char *module_name,
                uint32_t library_nid, uint32_t function_nid,
                uintptr_t *function)
            {
                resolve_order = ++call_index;
                if (strcmp(module_name, "SceShellSvc") != 0 ||
                    library_nid != SHELL_UTIL_LIBRARY_NID ||
                    function_nid != SHELL_REQUEST_COLD_RESET_NID)
                    return -2;
                if (resolve_result < 0)
                    return resolve_result;
                *function = (uintptr_t)shell_request_cold_reset;
                return 0;
            }

            int main(void)
            {
                reset_state();
                if (reboot_request() != 0 ||
                    create_order != 1 || start_order != 2 ||
                    expect_order != 3 ||
                    resolve_order != 4 || shell_order != 5 ||
                    power_event_order != 0 || syscon_order != 0 ||
                    shell_argument != 0 ||
                    watchdog_entry == 0)
                    return 1;

                if (watchdog_entry(0, 0) != 0 ||
                    delay_count != 2 ||
                    delay_us[0] != WATCHDOG_DELAY_US ||
                    delay_us[1] != WATCHDOG_DELAY_US ||
                    delay_order[0] != 6 || power_event_order != 7 ||
                    delay_order[1] != 8 || syscon_order != 9 ||
                    exit_order != 10 || exit_delete_count != 1)
                    return 2;

                reset_state();
                resolve_result = -3;
                if (reboot_request() != resolve_result ||
                    shell_order != 0 || power_event_order != 0 ||
                    syscon_order != 0 || watchdog_entry == 0)
                    return 3;
                if (watchdog_entry(0, 0) != 0 ||
                    power_event_order == 0 || syscon_order == 0)
                    return 4;

                reset_state();
                shell_result = -4;
                if (reboot_request() != shell_result ||
                    shell_order != 5 || power_event_order != 0 ||
                    syscon_order != 0 || watchdog_entry == 0)
                    return 5;

                reset_state();
                create_result = -5;
                if (reboot_request() != syscon_result ||
                    start_order != 0 || expect_order != 0 ||
                    resolve_order != 2 ||
                    shell_order != 3 || delay_order[0] != 4 ||
                    power_event_order != 5 || delay_order[1] != 6 ||
                    syscon_order != 7)
                    return 6;

                reset_state();
                start_result = -6;
                if (reboot_request() != syscon_result ||
                    delete_count != 1 || expect_order != 0 ||
                    resolve_order != 3 ||
                    shell_order != 4 || delay_order[0] != 5 ||
                    power_event_order != 6 || delay_order[1] != 7 ||
                    syscon_order != 8)
                    return 7;

                return 0;
            }
            """,
            ("src/reboot.c",),
            {
                "psp2/kernel/threadmgr.h": r"""
                    #ifndef TEST_THREADMGR_H
                    #define TEST_THREADMGR_H
                    typedef int SceUID;
                    typedef int (*SceKernelThreadEntry)(
                        unsigned int, void *);
                    SceUID sceKernelCreateThread(const char *name,
                        SceKernelThreadEntry entry, int priority,
                        unsigned int stack_size,
                        unsigned int attributes,
                        int cpu_affinity_mask, const void *option);
                    int sceKernelStartThread(SceUID thread_id,
                        unsigned int argument_size,
                        const void *arguments);
                    int sceKernelDeleteThread(SceUID thread_id);
                    int sceKernelDelayThread(unsigned int delay);
                    int sceKernelExitDeleteThread(int status);
                    #endif
                """,
                "vitacompanion_kernel.h": r"""
                    #ifndef TEST_VITACOMPANION_KERNEL_H
                    #define TEST_VITACOMPANION_KERNEL_H
                    int vitaCompanionKernelRequestReboot(void);
                    int vitaCompanionKernelForceReboot(void);
                    #endif
                """,
                "taihen.h": r"""
                    #ifndef TEST_TAIHEN_H
                    #define TEST_TAIHEN_H
                    #include <stdint.h>
                    int taiGetModuleExportFunc(const char *module_name,
                        uint32_t library_nid, uint32_t function_nid,
                        uintptr_t *function);
                    #endif
                """,
            },
        )

    def test_kernel_reboot_resolves_power_event_and_forces_syscon(self):
        kernel_reboot_path = ROOT / "kernel" / "reboot.c"
        kernel_header_path = ROOT / "kernel" / "reboot.h"
        threadmgr_stub_path = (ROOT / "kernel" /
                               "threadmgr_event_flag_list.S")

        self.assertTrue(kernel_reboot_path.exists())
        self.assertTrue(kernel_header_path.exists())
        self.assertTrue(threadmgr_stub_path.exists())

        kernel_source = kernel_reboot_path.read_text()
        kernel_main_source = (ROOT / "kernel" / "main.c").read_text()
        threadmgr_stub_source = threadmgr_stub_path.read_text()
        public_header = (ROOT / "include" /
                         "vitacompanion_kernel.h").read_text()
        exports = (ROOT / "kernel" /
                   "vitacompanion_kernel.yml").read_text()
        user_exports = (ROOT / "vitacompanion.yml").read_text()
        cmake_source = (ROOT / "CMakeLists.txt").read_text()

        self.assertNotIn("PowerRequestColdReset", kernel_source)
        self.assertNotIn("ksceGUID", kernel_source)
        self.assertNotIn("vitacompanion_reboot_initialize",
                         kernel_main_source)
        self.assertIn("VITACOMPANION_KERNEL_ABI_VERSION 7", public_header)
        self.assertIn("vitaCompanionKernelRequestReboot", public_header)
        self.assertIn("vitaCompanionKernelForceReboot", public_header)
        self.assertIn("vitaCompanionKernelRequestReboot", exports)
        self.assertIn("vitaCompanionKernelForceReboot", exports)
        self.assertIn("minor: 15", exports)
        self.assertIn("minor: 15", user_exports)
        self.assertIn("kernel/reboot.c", cmake_source)
        self.assertIn("kernel/threadmgr_event_flag_list.S", cmake_source)
        self.assertIn("SceSysconForDriver_stub", cmake_source)
        self.assertNotIn("SceSysmemForKernel_stub", cmake_source)
        self.assertIn(".vitalink.fstubs.SceThreadmgrForDriver",
                      threadmgr_stub_source)
        self.assertIn("0xE2C40624", threadmgr_stub_source)
        self.assertIn("0x5870C73A", threadmgr_stub_source)

        compile_and_run(
            r"""
            #include "kernel/reboot.h"

            #include <psp2kern/kernel/sysmem.h>
            #include <stdint.h>
            #include <string.h>

            #define TARGET_UID 0x105
            #define MEMBLOCK_UID 0x201

            typedef struct {
                SceSize size;
                SceUID event_flag_id;
                char name[32];
                uint32_t attributes;
                uint32_t initial_pattern;
                uint32_t current_pattern;
                int waiting_threads;
            } test_event_flag_info;

            static test_event_flag_info info_storage[3];
            static int enumerate_count;
            static int grow_once = 1;
            static int alloc_count;
            static int get_base_count;
            static int free_count;
            static int set_count;
            static int set_failures_remaining;
            static SceUID last_set_uid;
            static unsigned int last_set_bits;
            static int syscon_count;
            static int last_syscon_type;
            static int last_syscon_mode;

            int SceThreadmgrForDriver_5870C73A(int visibility,
                test_event_flag_info *infos, SceSize size,
                SceSize *actual)
            {
                ++enumerate_count;
                if (visibility != 7)
                    return -2;
                if (infos == 0)
                {
                    if (size != 0 || actual != 0)
                        return -3;
                    return 3;
                }
                if (size < sizeof(info_storage) || actual == 0)
                    return -4;

                memset(info_storage, 0, sizeof(info_storage));
                info_storage[0].event_flag_id = 0x103;
                strcpy(info_storage[0].name, "OtherEvent");
                info_storage[1].event_flag_id = TARGET_UID;
                strcpy(info_storage[1].name, "ScePowerMain");
                info_storage[2].event_flag_id = 0x107;
                strcpy(info_storage[2].name, "AnotherEvent");
                *actual = 3;
                if (grow_once)
                {
                    grow_once = 0;
                    return 4;
                }
                return 3;
            }

            SceUID ksceKernelAllocMemBlock(const char *name,
                SceKernelMemBlockType type, SceSize size,
                const void *option)
            {
                if (strcmp(name, "vitacompanion_reboot_flags") != 0 ||
                    type != SCE_KERNEL_MEMBLOCK_TYPE_KERNEL_RW ||
                    size != 0x1000 || option != 0)
                    return -5;
                ++alloc_count;
                return MEMBLOCK_UID;
            }

            int ksceKernelGetMemBlockBase(SceUID uid, void **base)
            {
                if (uid != MEMBLOCK_UID)
                    return -6;
                ++get_base_count;
                *base = info_storage;
                return 0;
            }

            int ksceKernelFreeMemBlock(SceUID uid)
            {
                if (uid != MEMBLOCK_UID)
                    return -7;
                ++free_count;
                return 0;
            }

            int ksceKernelSetEventFlag(SceUID uid, unsigned int bits)
            {
                ++set_count;
                last_set_uid = uid;
                last_set_bits = bits;
                if (set_failures_remaining > 0)
                {
                    --set_failures_remaining;
                    return -8;
                }
                return 0;
            }

            int ksceSysconSetPowerMode(int type, int mode)
            {
                ++syscon_count;
                last_syscon_type = type;
                last_syscon_mode = mode;
                return -9;
            }

            int main(void)
            {
                if (vitacompanion_reboot_request_power_event() != 0 ||
                    set_count != 1 || last_set_uid != TARGET_UID ||
                    last_set_bits != 0x80 || enumerate_count != 4 ||
                    alloc_count != 2 || get_base_count != 2 ||
                    free_count != 2)
                    return 1;

                if (vitacompanion_reboot_request_power_event() != 0 ||
                    set_count != 2 || enumerate_count != 4)
                    return 2;

                set_failures_remaining = 1;
                if (vitacompanion_reboot_request_power_event() != 0 ||
                    set_count != 4 || enumerate_count != 6 ||
                    alloc_count != 3 || free_count != 3)
                    return 3;

                if (vitacompanion_reboot_force_syscon() != -9 ||
                    syscon_count != 1 || last_syscon_type != 2 ||
                    last_syscon_mode != 0)
                    return 4;

                return 0;
            }
            """,
            ("kernel/reboot.c",),
            {
                "psp2kern/kernel/sysmem.h": r"""
                    #ifndef TEST_KERNEL_SYSMEM_H
                    #define TEST_KERNEL_SYSMEM_H
                    typedef int SceUID;
                    typedef unsigned int SceSize;
                    typedef unsigned int SceKernelMemBlockType;
                    #define SCE_KERNEL_MEMBLOCK_TYPE_KERNEL_RW 0x1020D006u
                    SceUID ksceKernelAllocMemBlock(const char *name,
                        SceKernelMemBlockType type, SceSize size,
                        const void *option);
                    int ksceKernelGetMemBlockBase(SceUID uid, void **base);
                    int ksceKernelFreeMemBlock(SceUID uid);
                    #endif
                """,
                "psp2kern/kernel/threadmgr/event_flags.h": r"""
                    #ifndef TEST_KERNEL_EVENT_FLAGS_H
                    #define TEST_KERNEL_EVENT_FLAGS_H
                    #include <psp2kern/kernel/sysmem.h>
                    int ksceKernelSetEventFlag(SceUID uid,
                        unsigned int bits);
                    #endif
                """,
                "psp2kern/kernel/syscon.h": r"""
                    #ifndef TEST_KERNEL_SYSCON_H
                    #define TEST_KERNEL_SYSCON_H
                    int ksceSysconSetPowerMode(int type, int mode);
                    #endif
                """,
            },
            include_dirs=(".",),
        )

    def test_command_chains_accept_optional_trailing_semicolons(self):
        compile_and_run(
            r"""
            #include "parser.h"

            #include <stdlib.h>
            #include <string.h>

            int main(void)
            {
                char chain[] =
                    " press cross; wait 100ms; release cross; \r\n";
                char single[] = "version\n";
                char *commands[8] = {0};
                char *args[4] = {0};
                size_t count = 0;

                if (!parse_cmd_chain(chain, sizeof(chain) - 1,
                        commands, 8, &count) || count != 3)
                    return 1;

                if (parse_cmd(commands[0], strlen(commands[0]),
                        args, 4) != 2 ||
                    strcmp(args[0], "press") != 0 ||
                    strcmp(args[1], "cross") != 0)
                    return 2;

                memset(commands, 0, sizeof(commands));
                count = 0;
                if (!parse_cmd_chain(single, sizeof(single) - 1,
                        commands, 8, &count) || count != 1 ||
                    strcmp(commands[0], "version") != 0)
                    return 3;

                return 0;
            }
            """,
            ("src/parser.c",),
        )

    def test_command_chain_limit_is_reported(self):
        compile_and_run(
            r"""
            #include "parser.h"

            int main(void)
            {
                char chain[] = "version;version\n";
                char *commands[1] = {0};
                size_t count = 0;

                return parse_cmd_chain(chain, sizeof(chain) - 1,
                    commands, 1, &count) ? 1 : 0;
            }
            """,
            ("src/parser.c",),
        )

    def test_too_many_arguments_are_noticed(self):
        dispatch = (ROOT / "src" / "cmd_dispatch.c").read_text()
        definitions = (ROOT / "src" / "cmd_definitions.c").read_text()
        arg_max = int(re.search(r"#define ARG_MAX (\d+)", dispatch).group(1))
        most = max(int(count) for count in re.findall(
            r"\.max_arg_count = (\d+)", definitions))

        # The name, the arguments, and one too many.
        self.assertGreaterEqual(arg_max, 1 + most + 1)

    def test_wait_units_are_milliseconds_and_seconds_only(self):
        compile_and_run(
            r"""
            #include "parser.h"

            #include <stdint.h>

            static int expect_valid(const char *value, uint32_t expected)
            {
                uint32_t actual = 0;
                return !parse_wait_duration_ms(value, &actual) ||
                    actual != expected;
            }

            int main(void)
            {
                uint32_t value;

                if (expect_valid("1000ms", 1000) ||
                    expect_valid("3s", 3000) ||
                    expect_valid("0ms", 0))
                    return 1;

                if (parse_wait_duration_ms("5f", &value) ||
                    parse_wait_duration_ms("1000", &value) ||
                    parse_wait_duration_ms("1.5s", &value) ||
                    parse_wait_duration_ms("3S", &value) ||
                    parse_wait_duration_ms("4294968s", &value))
                    return 2;

                return 0;
            }
            """,
            ("src/parser.c",),
        )

    def test_input_parser_covers_buttons_sticks_touches_and_reset(self):
        compile_and_run(
            r"""
            #include <vitacompanion_input.h>

            #include <stdint.h>

            int main(void)
            {
                vitacompanion_input_action action;
                char *cross[] = {"press", "cross"};
                char *stick[] = {"press", "left-stick", "0", "255"};
                char *touch[] = {
                    "press", "front-touch", "3", "1919", "1087"
                };
                char *release_touch[] = {
                    "release", "front-touch", "3"
                };
                char *release_all[] = {"release", "all"};
                char *bad_stick[] = {
                    "press", "right-stick", "256", "0"
                };
                char *bad_touch[] = {
                    "press", "rear-touch", "4", "0", "0"
                };

                if (vitacompanion_parse_press(cross, 2, &action) < 0 ||
                    action.type != VITACOMPANION_INPUT_BUTTON ||
                    action.data.button.mask != 0x00004000 ||
                    !action.active)
                    return 1;

                if (vitacompanion_parse_press(stick, 4, &action) < 0 ||
                    action.type != VITACOMPANION_INPUT_ANALOG ||
                    action.data.analog.stick != VITACOMPANION_STICK_LEFT ||
                    action.data.analog.x != 0 ||
                    action.data.analog.y != 255)
                    return 2;

                if (vitacompanion_parse_press(touch, 5, &action) < 0 ||
                    action.type != VITACOMPANION_INPUT_TOUCH ||
                    !action.active ||
                    action.data.touch.slot != 3 ||
                    action.data.touch.x != 1919 ||
                    action.data.touch.y != 1087)
                    return 3;

                if (vitacompanion_parse_release(
                        release_touch, 3, &action) < 0 ||
                    action.type != VITACOMPANION_INPUT_TOUCH ||
                    action.active)
                    return 4;

                if (vitacompanion_parse_release(
                        release_all, 2, &action) < 0 ||
                    action.type != VITACOMPANION_INPUT_RESET)
                    return 5;

                if (vitacompanion_parse_press(
                        bad_stick, 4, &action) >= 0 ||
                    vitacompanion_parse_press(
                        bad_touch, 5, &action) >= 0)
                    return 6;

                return 0;
            }
            """,
            ("src/input_parse.c",),
        )

    def test_version_comes_from_loaded_module_metadata(self):
        source = (ROOT / "src" / "version.c").read_text()
        self.assertIn("sceKernelGetModuleIdByAddr", source)
        self.assertIn("sceKernelGetModuleInfo", source)
        self.assertRegex(
            source,
            r"info\.modver\[1\].*info\.modver\[0\]",
        )

    def test_quit_replaces_kill_and_destroy_commands(self):
        source = (ROOT / "src" / "cmd_definitions.c").read_text()
        self.assertIn('{.name = "quit"', source)
        self.assertIn('strcmp(arg_list[1], "all")', source)
        self.assertNotIn('{.name = "kill"', source)
        self.assertNotIn('{.name = "destroy"', source)

    def test_kernel_touch_contacts_keep_stable_ids(self):
        source = (ROOT / "kernel" / "touch_patch.c").read_text()
        self.assertIn("SYNTHETIC_TOUCH_ID_BASE + slot", source)
        self.assertIn("current->reportNum++", source)
        self.assertIn("points[slot].active", source)

    def test_kernel_touch_patch_handles_batches_and_port_limits(self):
        compile_and_run(
            r"""
            #include "touch_patch.h"

            #include <string.h>

            static int report_matches(const SceTouchReport *report,
                unsigned int id, int x, int y)
            {
                unsigned int i;

                if (report->id != id || report->force != 0x80 ||
                    report->x != x || report->y != y || report->info != 0)
                    return 0;
                for (i = 0; i < sizeof(report->reserved); ++i)
                {
                    if (report->reserved[i] != 0)
                        return 0;
                }
                return 1;
            }

            int main(void)
            {
                vitacompanion_touch_point points[VITACOMPANION_TOUCH_SLOTS];
                SceTouchData front[2];
                SceTouchData rear;

                memset(points, 0, sizeof(points));
                memset(front, 0, sizeof(front));
                memset(&rear, 0, sizeof(rear));

                if (sizeof(SceTouchReport) != 0x10 ||
                    sizeof(SceTouchData) != 0x90)
                    return 1;

                points[0].active = 1;
                points[0].x = 120;
                points[0].y = 240;
                points[2].active = 1;
                points[2].x = 960;
                points[2].y = 544;

                front[0].timeStamp = 123;
                front[0].status = 0x12345678;
                front[0].reportNum = 1;
                front[0].report[0].id = 7;
                front[1].timeStamp = 456;
                front[1].reportNum = 5;

                if (vitacompanion_patch_touch_data(
                        VITACOMPANION_TOUCH_FRONT, front, 2, points) != 3)
                    return 2;
                if (front[0].timeStamp != 123 ||
                    front[0].status != 0x12345678 ||
                    front[0].reportNum != 3 ||
                    front[0].report[0].id != 7 ||
                    !report_matches(&front[0].report[1], 0x70, 120, 240) ||
                    !report_matches(&front[0].report[2], 0x72, 960, 544))
                    return 3;
                if (front[1].timeStamp != 456 || front[1].reportNum != 6 ||
                    !report_matches(&front[1].report[5], 0x70, 120, 240))
                    return 4;

                rear.reportNum = 3;
                if (vitacompanion_patch_touch_data(
                        VITACOMPANION_TOUCH_REAR, &rear, 1, points) != 1 ||
                    rear.reportNum != 4 ||
                    !report_matches(&rear.report[3], 0x70, 120, 240))
                    return 5;

                rear.reportNum = 4;
                if (vitacompanion_patch_touch_data(
                        VITACOMPANION_TOUCH_REAR, &rear, 1, points) != 0 ||
                    rear.reportNum != 4 ||
                    vitacompanion_patch_touch_data(
                        VITACOMPANION_TOUCH_FRONT, front, 0, points) != 0 ||
                    vitacompanion_patch_touch_data(2, front, 2, points) != 0 ||
                    vitacompanion_patch_touch_data(
                        VITACOMPANION_TOUCH_FRONT, 0, 2, points) != 0 ||
                    vitacompanion_patch_touch_data(
                        VITACOMPANION_TOUCH_FRONT, front, 2, 0) != 0)
                    return 6;

                return 0;
            }
            """,
            ("kernel/touch_patch.c",),
            headers={
                "psp2/touch.h": r"""
                    #ifndef TEST_PSP2_TOUCH_H
                    #define TEST_PSP2_TOUCH_H

                    #include <stdint.h>

                    #define SCE_TOUCH_MAX_REPORT 8

                    typedef struct SceTouchReport {
                        uint8_t id;
                        uint8_t force;
                        int16_t x;
                        int16_t y;
                        uint8_t reserved[8];
                        uint16_t info;
                    } SceTouchReport;

                    typedef struct SceTouchData {
                        uint64_t timeStamp;
                        uint32_t status;
                        uint32_t reportNum;
                        SceTouchReport report[SCE_TOUCH_MAX_REPORT];
                    } SceTouchData;

                    #endif
                """,
            },
            include_dirs=("kernel",),
        )

    def test_kernel_hooks_region_ext_user_exports(self):
        source = (ROOT / "kernel" / "main.c").read_text()
        cmake = (ROOT / "CMakeLists.txt").read_text()

        self.assertIn("0x3E4F4A81", source)
        self.assertIn("0x2CF6D7E2", source)
        self.assertIn("0x9F0ACAF9", source)
        self.assertIn("ksceKernelCopyFromUser", source)
        self.assertIn("ksceKernelCopyToUser", source)
        self.assertIn("ksceKernelPowerTick", source)
        self.assertIn("SceKernelSuspendForDriver_stub", cmake)
        self.assertIn("SceSysmemForDriver_stub", cmake)

    def test_input_requires_the_expected_kernel_api(self):
        compile_and_run(
            r"""
            #include "input.h"
            #include <vitacompanion_kernel.h>

            static int api_version = -1;
            static int api_version_call_count;
            static int reset_count;

            int vitaCompanionKernelRecordStop(void *output, uint32_t capacity)
            {
                (void)output;
                (void)capacity;
                return 0;
            }

            int vitaCompanionKernelGetApiVersion(void)
            {
                ++api_version_call_count;
                return api_version;
            }

            int vitaCompanionKernelSetButtons(
                uint32_t buttons, int pressed)
            {
                (void)buttons;
                (void)pressed;
                return 0;
            }

            int vitaCompanionKernelSetAnalog(
                int stick, int x, int y, int active)
            {
                (void)stick;
                (void)x;
                (void)y;
                (void)active;
                return 0;
            }

            int vitaCompanionKernelSetTouch(
                int port, int slot_and_active, int x, int y)
            {
                (void)port;
                (void)slot_and_active;
                (void)x;
                (void)y;
                return 0;
            }

            int vitaCompanionKernelReset(void)
            {
                ++reset_count;
                return 0;
            }

            int main(void)
            {
                if (input_start() >= 0 ||
                    input_is_ready() ||
                    api_version_call_count != 1)
                    return 1;

                input_end();
                if (reset_count != 0)
                    return 2;

                api_version = VITACOMPANION_KERNEL_ABI_VERSION;
                if (input_start() < 0 ||
                    !input_is_ready() ||
                    api_version_call_count != 2)
                    return 3;

                input_end();
                if (input_is_ready() || reset_count != 1)
                    return 4;

                return 0;
            }
            """,
            ("src/input.c",),
        )

    def test_touch_active_flag_uses_four_argument_kernel_call(self):
        compile_and_run(
            r"""
            #include "input.h"
            #include <vitacompanion_input.h>
            #include <vitacompanion_kernel.h>

            static int last_port = -1;
            static int last_slot_and_active = -1;
            static int last_x = -1;
            static int last_y = -1;

            int vitaCompanionKernelRecordStop(void *output, uint32_t capacity)
            {
                (void)output;
                (void)capacity;
                return 0;
            }

            int vitaCompanionKernelGetApiVersion(void)
            {
                return VITACOMPANION_KERNEL_ABI_VERSION;
            }

            int vitaCompanionKernelSetButtons(uint32_t buttons, int pressed)
            {
                (void)buttons;
                (void)pressed;
                return 0;
            }

            int vitaCompanionKernelSetAnalog(
                int stick, int x, int y, int active)
            {
                (void)stick;
                (void)x;
                (void)y;
                (void)active;
                return 0;
            }

            int vitaCompanionKernelSetTouch(
                int port, int slot_and_active, int x, int y)
            {
                last_port = port;
                last_slot_and_active = slot_and_active;
                last_x = x;
                last_y = y;
                return 0;
            }

            int vitaCompanionKernelReset(void)
            {
                return 0;
            }

            int main(void)
            {
                vitacompanion_input_action action;
                char *press[] = {"press", "front-touch", "2", "960", "544"};
                char *release[] = {"release", "front-touch", "2"};

                if (input_start() < 0 ||
                    vitacompanion_parse_press(press, 5, &action) < 0 ||
                    input_apply(&action) < 0 ||
                    last_port != VITACOMPANION_TOUCH_FRONT ||
                    last_slot_and_active !=
                        (VITACOMPANION_TOUCH_ACTIVE_FLAG | 2) ||
                    last_x != 960 || last_y != 544)
                    return 1;

                if (vitacompanion_parse_release(release, 3, &action) < 0 ||
                    input_apply(&action) < 0 ||
                    last_slot_and_active != 2)
                    return 2;

                input_end();
                return 0;
            }
            """,
            ("src/input.c", "src/input_parse.c"),
        )

    def test_kernel_module_is_a_required_taihen_dependency(self):
        input_source = (ROOT / "src" / "input.c").read_text()
        cmake_source = (ROOT / "CMakeLists.txt").read_text()
        readme = (ROOT / "README.md").read_text()

        self.assertNotIn("taiLoadStartKernelModule", input_source)
        self.assertNotIn("_vshKernelSearchModuleByName", input_source)
        self.assertNotIn("VITACOMPANION_KERNEL_PATH", cmake_source)
        self.assertIn(
            "${CMAKE_CURRENT_BINARY_DIR}/libvitacompanion_kernel_stub.a",
            cmake_source,
        )
        self.assertNotIn(
            "libvitacompanion_kernel_stub_weak.a",
            cmake_source,
        )
        self.assertIn(
            "*KERNEL\nur0:tai/vitacompanion/vitacompanion_kernel.skprx",
            readme,
        )
        self.assertIn(
            "The kernel module is required",
            readme,
        )


if __name__ == "__main__":
    unittest.main()
