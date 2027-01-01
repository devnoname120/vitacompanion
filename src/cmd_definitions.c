#include "cmd_definitions.h"
#include "input.h"
#include "nosleep.h"

#include <vitacompanion_kernel.h>
#include "parser.h"
#include "promote.h"
#include "reboot.h"
#include "recover.h"
#include "screenshot.h"
#include "record.h"
#include "settings.h"
#include "command_limits.h"
#include "usb.h"
#include "version.h"
#include <stdarg.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <vitasdk.h>

#define COUNT_OF(arr) (sizeof(arr) / sizeof(arr[0]))

static bool validate_press(char **arg_list, size_t arg_count,
    char *res_msg);
static bool validate_release(char **arg_list, size_t arg_count,
    char *res_msg);
static bool validate_wait(char **arg_list, size_t arg_count,
    char *res_msg);
static bool validate_record(char **arg_list, size_t arg_count,
    char *res_msg);
static bool append_help_line(char **cursor, size_t *remaining,
    size_t command_width, const char *command,
    const char *description);

const cmd_definition cmd_definitions[] = {
    {.name = "config", .description = "Show or change what is kept across reboots", .min_arg_count = 0, .max_arg_count = 2, .validator = NULL, .executor = &cmd_config},
    {.name = "help", .description = "Display this help screen", .min_arg_count = 0, .max_arg_count = 0, .validator = NULL, .executor = &cmd_help},
    {.name = "kmod", .description = "Load, unload or reload a kernel plugin", .min_arg_count = 2, .max_arg_count = 3, .validator = &validate_plugin, .executor = &cmd_plugin},
    {.name = "launch", .description = "Launch an app by Title ID", .min_arg_count = 1, .max_arg_count = 1, .validator = NULL, .executor = &cmd_launch},
    /* `config nosleep` before 1.14, still there for scripts. */
    {.name = "nosleep", .description = NULL, .min_arg_count = 1, .max_arg_count = 1, .validator = NULL, .executor = &cmd_nosleep},
    /* `screen` before 1.14, which acted like the power button until then. */
    {.name = "panel", .description = NULL, .min_arg_count = 1, .max_arg_count = 1, .validator = NULL, .executor = &cmd_screen},
    {.name = "press", .description = "Press or position a synthetic input", .min_arg_count = 1, .max_arg_count = 4, .validator = &validate_press, .executor = &cmd_press},
    {.name = "promote", .description = "Promote an extracted app directory", .min_arg_count = 1, .max_arg_count = 1, .validator = NULL, .executor = &cmd_promote},
    {.name = "quit", .description = "Quit an app by Title ID, or all apps", .min_arg_count = 1, .max_arg_count = 1, .validator = NULL, .executor = &cmd_quit},
    {.name = "reboot", .description = "Reboot the console", .min_arg_count = 0, .max_arg_count = 0, .validator = NULL, .executor = &cmd_reboot},
    {.name = "record", .description = "Start or stop input recording", .min_arg_count = 1, .max_arg_count = 1, .validator = &validate_record, .executor = &cmd_record},
    {.name = "release", .description = "Release a synthetic input", .min_arg_count = 1, .max_arg_count = 2, .validator = &validate_release, .executor = &cmd_release},
    {.name = "screen", .description = "Turn the screen on or off: the app goes on", .min_arg_count = 1, .max_arg_count = 1, .validator = NULL, .executor = &cmd_screen},
    {.name = "screenshot", .description = "Request a native screenshot", .min_arg_count = 0, .max_arg_count = 0, .validator = NULL, .executor = &cmd_screenshot},
    {.name = "standby", .description = "Put the console in standby mode", .min_arg_count = 0, .max_arg_count = 0, .validator = NULL, .executor = &cmd_standby},
    {.name = "syscon", .description = "Read or change the power settings of Syscon", .min_arg_count = 1, .max_arg_count = 4, .validator = &validate_syscon, .executor = &cmd_syscon},
    {.name = "umod", .description = "Load, unload or reload a user plugin, in SceShell or an app", .min_arg_count = 2, .max_arg_count = 4, .validator = &validate_plugin, .executor = &cmd_plugin},
    {.name = "uninstall", .description = "Uninstall an app by Title ID", .min_arg_count = 1, .max_arg_count = 1, .validator = NULL, .executor = &cmd_uninstall},
    {.name = "usb", .description = "Control the USB connection: on, off, video or status", .min_arg_count = 1, .max_arg_count = 1, .validator = NULL, .executor = &cmd_usb},
    {.name = "version", .description = "Display the Vita Companion version", .min_arg_count = 0, .max_arg_count = 0, .validator = NULL, .executor = &cmd_version},
    {.name = "wait", .description = "Wait for a duration such as 100ms or 3s", .min_arg_count = 1, .max_arg_count = 1, .validator = &validate_wait, .executor = &cmd_wait}
};

extern volatile int run;
extern volatile int net_connected;

const cmd_definition *cmd_get_definition(char *cmd_name) {
  for (unsigned int i = 0; i < COUNT_OF(cmd_definitions); i++) {
    if (!strcmp(cmd_name, cmd_definitions[i].name)) {
      return &(cmd_definitions[i]);
    }
  }

  return NULL;
}

void cmd_help(char **arg_list, size_t arg_count, char *res_msg) {
  char *cursor = res_msg;
  size_t remaining = CMD_RESPONSE_MAX;
  size_t longest_cmd = strlen("Command");

  (void)arg_list;
  (void)arg_count;
  res_msg[0] = '\0';

  for (size_t i = 0; i < COUNT_OF(cmd_definitions); ++i) {
    size_t cmd_length = strlen(cmd_definitions[i].name);

    if (cmd_definitions[i].description && cmd_length > longest_cmd) {
      longest_cmd = cmd_length;
    }
  }

  if (!append_help_line(&cursor, &remaining, longest_cmd,
      "Command", "Description"))
    return;

  for (size_t i = 0; i < COUNT_OF(cmd_definitions); ++i) {
    /* An old name, which still works. */
    if (!cmd_definitions[i].description)
      continue;
    if (!append_help_line(&cursor, &remaining, longest_cmd,
        cmd_definitions[i].name, cmd_definitions[i].description))
      return;
  }
}

static bool append_help_line(char **cursor, size_t *remaining,
    size_t command_width, const char *command,
    const char *description)
{
  size_t command_length = strlen(command);
  size_t description_length = strlen(description);
  size_t padding = command_width > command_length ?
    command_width - command_length : 0;
  size_t line_length = command_length + padding + 2 +
    description_length + 1;

  if (line_length >= *remaining)
    return false;

  memcpy(*cursor, command, command_length);
  *cursor += command_length;
  memset(*cursor, ' ', padding);
  *cursor += padding;
  memcpy(*cursor, "\t\t", 2);
  *cursor += 2;
  memcpy(*cursor, description, description_length);
  *cursor += description_length;
  *(*cursor)++ = '\n';
  **cursor = '\0';
  *remaining -= line_length;
  return true;
}


void cmd_quit(char **arg_list, size_t arg_count, char *res_msg) {
  if (!strcmp(arg_list[1], "all")) {
    sceAppMgrDestroyOtherApp();
    strcpy(res_msg, "Apps quit.\n");
  } else if (sceAppMgrDestroyAppByName(arg_list[1]) < 0) {
    strcpy(res_msg, "Error: cannot quit the app. Is the TITLEID correct?\n");
  } else {
    strcpy(res_msg, "Quit.\n");
  }
}

void cmd_nosleep(char **arg_list, size_t arg_count, char *res_msg) {
  static const char *const messages[] = {
    [NOSLEEP_NEVER] = "No-sleep disabled.\n",
    [NOSLEEP_PLUGGED] = "No-sleep enabled while plugged in.\n",
    [NOSLEEP_BATTERY] = "No-sleep enabled while plugged in or at 20% battery or more.\n",
    [NOSLEEP_ALWAYS] = "No-sleep enabled.\n"
  };
  nosleep_mode mode;
  int result = 0;

  (void)arg_count;
  if (nosleep_parse_mode(arg_list[1], &mode)) {
    result = nosleep_set_mode(mode);
  } else if (strcmp(arg_list[1], "status")) {
    strcpy(res_msg, "Error: param should be 'never', 'plugged', 'battery', 'always' or 'status'\n");
    return;
  }

  if (result < 0)
    snprintf(res_msg, CMD_RESPONSE_MAX,
      "%sError: could not save it (0x%08X).\n",
      messages[nosleep_get_mode()], (uint32_t)result);
  else
    strcpy(res_msg, messages[nosleep_get_mode()]);
}

void cmd_launch(char **arg_list, size_t arg_count, char *res_msg) {
  char uri[32];
  SceInt32 ids[8];
  /* Another app open: the shell first asks to close it. */
  int others = sceAppMgrGetRunningAppIdListForShell(ids, 8);

  snprintf(uri, 32, "psgm:play?titleid=%s", arg_list[1]);

  if (sceAppMgrLaunchAppByUri(0x20000, uri) < 0) {
    strcpy(res_msg, "Error: cannot launch the app. Is the TITLEID correct?\n");
  } else {
    /* From the lock screen or another LiveArea the shell may stop on the
     * app's LiveArea ("Continue") instead of bringing it to the front, and
     * the shell ignores synthetic input there. Asking again once the app
     * is running resumes it, like tapping Continue. Never while another
     * app is being closed for it: a second request in the middle of the
     * switch fails the launch (C1-2569-2) and can take the system down. */
    if (others == 0) {
      sceKernelDelayThread(2500 * 1000);
      /* Only if it has not started by now: a second request while the app
       * is starting fails it the same way. */
      if (sceAppMgrGetRunningAppIdListForShell(ids, 8) == 0)
        sceAppMgrLaunchAppByUri(0x20000, uri);
    }
    strcpy(res_msg, others > 0 ? "Launched (close the open app to start it).\n" : "Launched.\n");
  }
}

void cmd_reboot(char **arg_list, size_t arg_count, char *res_msg) {
  (void)arg_list;
  (void)arg_count;

  recover_expect_reboot();
  reboot_request();
  strcpy(res_msg, "Rebooting...\n");
}

void cmd_promote(char **arg_list, size_t arg_count, char *res_msg) {
  int result;

  (void)arg_count;
  result = promote_directory(arg_list[1]);
  switch (result) {
    case 0:
      strcpy(res_msg, "Promoted.\n");
      break;
    case VITACOMPANION_PROMOTE_ERROR_NOT_DIRECTORY:
      strcpy(res_msg, "Error: Only directory paths are supported; VPK files are not supported.\n");
      break;
    case VITACOMPANION_PROMOTE_ERROR_PATH_TOO_LONG:
      strcpy(res_msg, "Error: Directory path is too long.\n");
      break;
    case VITACOMPANION_PROMOTE_ERROR_INVALID_LAYOUT:
      strcpy(res_msg, "Error: Directory does not contain a promotable Vita application.\n");
      break;
    case VITACOMPANION_PROMOTE_ERROR_INVALID_SFO:
      strcpy(res_msg, "Error: sce_sys/param.sfo is malformed.\n");
      break;
    case VITACOMPANION_PROMOTE_ERROR_INVALID_TITLE_ID:
      strcpy(res_msg, "Error: TITLE_ID must contain exactly nine uppercase characters.\n");
      break;
    case VITACOMPANION_PROMOTE_ERROR_NO_MEMORY:
      strcpy(res_msg, "Error: Not enough memory to prepare the directory.\n");
      break;
    case VITACOMPANION_PROMOTE_ERROR_INCOMPLETE_IO:
      strcpy(res_msg, "Error: Could not completely read or write promotion metadata.\n");
      break;
    case VITACOMPANION_PROMOTE_ERROR_API_UNAVAILABLE:
      strcpy(res_msg, "Error: Promotion API is unavailable.\n");
      break;
    case VITACOMPANION_PROMOTE_ERROR_BUSY:
      strcpy(res_msg, "Error: Promotion service is busy.\n");
      break;
    default:
      snprintf(res_msg, CMD_RESPONSE_MAX,
        "Error: Could not promote directory (0x%08X).\n",
        (uint32_t)result);
      break;
  }
}

void cmd_uninstall(char **arg_list, size_t arg_count, char *res_msg) {
  int result;

  (void)arg_count;
  result = uninstall_title(arg_list[1]);
  switch (result) {
    case 0:
      strcpy(res_msg, "Uninstalled.\n");
      break;
    case VITACOMPANION_PROMOTE_ERROR_INVALID_TITLE_ID:
      strcpy(res_msg, "Error: TITLE_ID must contain exactly nine uppercase characters.\n");
      break;
    case VITACOMPANION_PROMOTE_ERROR_API_UNAVAILABLE:
      strcpy(res_msg, "Error: Promotion API is unavailable.\n");
      break;
    case VITACOMPANION_PROMOTE_ERROR_BUSY:
      strcpy(res_msg, "Error: Promotion service is busy.\n");
      break;
    default:
      snprintf(res_msg, CMD_RESPONSE_MAX,
        "Error: Could not uninstall app (0x%08X).\n",
        (uint32_t)result);
      break;
  }
}

void cmd_screenshot(char **arg_list, size_t arg_count, char *res_msg) {
  (void)arg_list;
  (void)arg_count;

  if (screenshot_request() < 0)
    strcpy(res_msg, "Error: Native screenshot request is unavailable.\n");
  else
    strcpy(res_msg, "Screenshot requested.\n");
}

static bool validate_record(char **arg_list, size_t arg_count, char *res_msg) {
  (void)arg_count;
  if (!strcmp(arg_list[1], "start") || !strcmp(arg_list[1], "stop"))
    return true;
  strcpy(res_msg, "Error: param should be 'start' or 'stop'\n");
  return false;
}

void cmd_record(char **arg_list, size_t arg_count, char *res_msg) {
  int result;
  (void)arg_count;

  if (!strcmp(arg_list[1], "start")) {
    result = record_start();
    if (result == 0)
      strcpy(res_msg, "Recording started.\n");
    else if (result == VITACOMPANION_RECORD_ERROR_BUSY)
      strcpy(res_msg, "Error: A recording is already active.\n");
    else
      strcpy(res_msg, "Error: Input recording is unavailable.\n");
    return;
  }

  result = record_stop(res_msg, CMD_RESPONSE_MAX);
  if (result == VITACOMPANION_RECORD_ERROR_INACTIVE)
    strcpy(res_msg, "Error: No recording is active.\n");
  else if (result == VITACOMPANION_RECORD_ERROR_FULL)
    strcpy(res_msg, "Error: Recording exceeded 1024 input changes; no partial replay returned.\n");
  else if (result < 0)
    strcpy(res_msg, "Error: Recording could not be represented as a complete replay.\n");
}

void cmd_screen(char **arg_list, size_t arg_count, char *res_msg) {
  char *state = arg_list[1];

  (void)arg_count;
  if (!strcmp(state, "on")) {
    vitaCompanionKernelSetPanel(1);
    /* The system may have turned it off as well. */
    scePowerRequestDisplayOn();
    strcpy(res_msg, "Turning screen on...\n");
  } else if (!strcmp(state, "off")) {
    vitaCompanionKernelSetPanel(0);
    strcpy(res_msg, "Turning screen off...\n");
  } else {
    strcpy(res_msg, "Error: param should be 'on' or 'off'\n");
  }
}

void cmd_standby(char **arg_list, size_t arg_count, char *res_msg) {
  (void)arg_list;
  (void)arg_count;
  nosleep_request_standby();
  strcpy(res_msg, "Entering standby...\n");
}

static bool validate_press(char **arg_list, size_t arg_count,
    char *res_msg)
{
  vitacompanion_input_action action;
  int result = vitacompanion_parse_press(arg_list, arg_count, &action);

  if (result < 0) {
    strcpy(res_msg, vitacompanion_input_parse_error(result));
    return false;
  }
  return true;
}

static bool validate_release(char **arg_list, size_t arg_count,
    char *res_msg)
{
  vitacompanion_input_action action;
  int result = vitacompanion_parse_release(arg_list, arg_count, &action);

  if (result < 0) {
    strcpy(res_msg, vitacompanion_input_parse_error(result));
    return false;
  }
  return true;
}

static bool validate_wait(char **arg_list, size_t arg_count,
    char *res_msg)
{
  uint32_t duration_ms;

  (void)arg_count;
  if (!parse_wait_duration_ms(arg_list[1], &duration_ms)) {
    strcpy(res_msg, "Error: Invalid duration.\n");
    return false;
  }
  return true;
}

void cmd_press(char **arg_list, size_t arg_count, char *res_msg)
{
  vitacompanion_input_action action;

  if (!input_is_ready()) {
    strcpy(res_msg, "Error: Input simulation is unavailable.\n");
    return;
  }

  if (vitacompanion_parse_press(arg_list, arg_count, &action) < 0 ||
      input_apply(&action) < 0) {
    strcpy(res_msg, "Error: Could not apply synthetic input.\n");
    return;
  }

  strcpy(res_msg, "Input pressed.\n");
}

void cmd_release(char **arg_list, size_t arg_count, char *res_msg)
{
  vitacompanion_input_action action;

  if (!input_is_ready()) {
    strcpy(res_msg, "Error: Input simulation is unavailable.\n");
    return;
  }

  if (vitacompanion_parse_release(arg_list, arg_count, &action) < 0 ||
      input_apply(&action) < 0) {
    strcpy(res_msg, "Error: Could not release synthetic input.\n");
    return;
  }

  strcpy(res_msg, "Input released.\n");
}

void cmd_wait(char **arg_list, size_t arg_count, char *res_msg)
{
  uint32_t duration_ms;

  (void)arg_count;
  if (!parse_wait_duration_ms(arg_list[1], &duration_ms)) {
    strcpy(res_msg, "Error: Invalid duration.\n");
    return;
  }

  /* Commands also arrive over USB with no network up: waiting must not
   * depend on the network, or press/wait/release collapses into one instant. */
  while (duration_ms > 0 && run) {
    uint32_t delay_ms = duration_ms > 50 ? 50 : duration_ms;
    sceKernelDelayThread(delay_ms * 1000);
    duration_ms -= delay_ms;
  }

  if (run)
    strcpy(res_msg, "Waited.\n");
}

void cmd_version(char **arg_list, size_t arg_count, char *res_msg)
{
  (void)arg_list;
  (void)arg_count;

  if (version_format(res_msg, CMD_RESPONSE_MAX) < 0)
    strcpy(res_msg, "Error: Could not read module version.\n");
}
