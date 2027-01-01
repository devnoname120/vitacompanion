/* `config`: shows and changes the settings that are kept across reboots. Each
 * one belongs to the file that uses it. */
#include "settings.h"

#include "cmd_definitions.h"
#include "command_limits.h"
#include "nosleep.h"
#include "recover.h"
#include "usb.h"
#include "wifi.h"

#include <stdio.h>
#include <string.h>

typedef struct {
  const char *name; /* also in the file */
  const char *(*value)(void);
  cmd_executor *executor; /* "status" describes it, anything else sets it */
} setting;

static const char *nosleep_value(void) {
  return nosleep_mode_name(nosleep_get_mode());
}

static const char *crash_value(void) {
  return recover_is_enabled() ? "on" : "off";
}

static const char *battery_button_value(void) {
  return nosleep_button_only_screen(false) ? "screen_off" : "standby";
}

static const char *charge_button_value(void) {
  return nosleep_button_only_screen(true) ? "screen_off" : "standby";
}

static const char *usb_value(void) {
  return usb_is_automatic() ? "auto" : "manual";
}

static void set_button(char **arg_list, size_t arg_count, char *res_msg) {
  const char *value = arg_list[1];
  bool on_charge = !strcmp(arg_list[0], "power_button_on_charge");
  char error[48] = "";
  int result = 0;

  (void)arg_count;
  if (!strcmp(value, "screen_off") || !strcmp(value, "standby")) {
    result = nosleep_set_button(on_charge, !strcmp(value, "screen_off"));
  } else if (strcmp(value, "status")) {
    strcpy(res_msg, "Error: value should be 'standby' or 'screen_off'\n");
    return;
  }
  if (result < 0)
    snprintf(error, sizeof(error), "Error: could not save it (0x%08X).\n", (unsigned int)result);
  snprintf(res_msg, CMD_RESPONSE_MAX, "%s, the power button %s.\n%s",
    on_charge ? "Plugged in" : "On battery",
    nosleep_button_only_screen(on_charge) ? "only turns off the screen" : "puts the console in standby mode", error);
}

static const char *wifi_value(void) {
  return wifi_reconnects() ? "reconnect" : "system";
}

static void set_wifi(char **arg_list, size_t arg_count, char *res_msg) {
  const char *value = arg_list[1];
  char error[48] = "";
  int result = 0;

  (void)arg_count;
  if (!strcmp(value, "reconnect") || !strcmp(value, "system")) {
    result = wifi_set_reconnect(!strcmp(value, "reconnect"));
  } else if (strcmp(value, "status")) {
    strcpy(res_msg, "Error: value should be 'reconnect' or 'system'\n");
    return;
  }
  if (result < 0)
    snprintf(error, sizeof(error), "Error: could not save it (0x%08X).\n", (unsigned int)result);
  snprintf(res_msg, CMD_RESPONSE_MAX, "%s%s", wifi_reconnects() ?
    "Connects to the Wi-Fi again after the system has given up.\n" :
    "The system alone connects to the Wi-Fi.\n", error);
}

/* `usb` also has actions, which are not settings. */
static void set_usb(char **arg_list, size_t arg_count, char *res_msg) {
  const char *value = arg_list[1];

  if (strcmp(value, "auto") && strcmp(value, "manual") && strcmp(value, "status"))
    strcpy(res_msg, "Error: value should be 'auto' or 'manual'\n");
  else
    cmd_usb(arg_list, arg_count, res_msg);
}

static const setting settings[] = {
  {"nosleep", nosleep_value, cmd_nosleep},
  {"power_button_on_battery", battery_button_value, set_button},
  {"power_button_on_charge", charge_button_value, set_button},
  {"restart_on_crash", crash_value, cmd_recover},
  {"usb", usb_value, set_usb},
  {"wifi", wifi_value, set_wifi},
};

#define SETTING_COUNT (sizeof(settings) / sizeof(settings[0]))

void cmd_config(char **arg_list, size_t arg_count, char *res_msg) {
  char *arguments[] = {arg_count > 1 ? arg_list[1] : NULL, arg_count > 2 ? arg_list[2] : "status"};
  size_t i;

  res_msg[0] = '\0';
  if (arg_count == 1) {
    for (i = 0; i < SETTING_COUNT; ++i)
      snprintf(res_msg + strlen(res_msg), 64, "%s=%s\n", settings[i].name, settings[i].value());
    return;
  }
  for (i = 0; i < SETTING_COUNT; ++i) {
    if (!strcmp(arguments[0], settings[i].name)) {
      settings[i].executor(arguments, 2, res_msg);
      return;
    }
  }
  strcpy(res_msg, "Error: setting should be 'nosleep', 'power_button_on_battery', 'power_button_on_charge', 'restart_on_crash', 'usb' or 'wifi'\n");
}
