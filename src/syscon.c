/* `syscon`: reads Syscon's settings and state, compares them with what
 * docs/auto-power-on.md was written for, and changes the few bits that it
 * covers. The kernel module does the same checks again before a change. */
#include "cmd_definitions.h"
#include "command_limits.h"
#include "config.h"

#include <psp2/io/fcntl.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <vitacompanion_kernel.h>
#include <vitacompanion_syscon.h>

#define LOG_WATCHDOG_POWER_OFFS 0x18
#define BACKUP_KEY "syscon_backup"

#define APPEND(out, ...) \
  do { \
    size_t used_ = strlen(out); \
    snprintf((out) + used_, CMD_RESPONSE_MAX - used_, __VA_ARGS__); \
  } while (0)

typedef struct {
  const char *name;
  const char *description;
  unsigned int bits;
} change_name;

static const change_name changes[] = {
  {"charger", "a charger turns the console on", VITACOMPANION_SYSCON_CHARGER},
  {"chargehold", "a computer does not wake the console to charge it", VITACOMPANION_SYSCON_CHARGE_HOLD},
  {"alarm", "the alarm can always turn the console on", VITACOMPANION_SYSCON_ALARM_OFF | VITACOMPANION_SYSCON_ALARM_SUSPEND},
};

#define CHANGE_COUNT (sizeof(changes) / sizeof(changes[0]))

static const char *model_name(uint32_t board) {
  switch (board >> 16 & 0xFF) {
    case 0x40:
    case 0x60:
      return "PCH-1000";
    case 0x80:
    case 0x82:
      return "PCH-2000";
    case 0x70:
    case 0x72:
      return "PS TV";
    default:
      return "unknown model";
  }
}

/* Reads a little-endian number of at most 4 bytes; exactly size, if not 0. */
static int read_number(int item, unsigned int offset, unsigned int size, uint32_t *value) {
  uint8_t data[4] = {0};
  int result = vitaCompanionKernelSysconRead(item, offset, data, size ? size : sizeof(data));

  if (result < 0)
    return result;
  if (size && result != (int)size)
    return VITACOMPANION_SYSCON_ERROR_REPLY;
  *value = data[0] | (uint32_t)data[1] << 8 | (uint32_t)data[2] << 16 | (uint32_t)data[3] << 24;
  return 0;
}

/* One line of the report. Returns 1 if the value is not the expected one, apart
 * from the bits that `syscon enable` changes. */
static int check(char *out, const char *name, int item, unsigned int offset, unsigned int size, uint32_t expected, uint32_t changeable) {
  uint32_t value;
  int result = read_number(item, offset, size, &value);

  if (result < 0) {
    APPEND(out, "FAIL  %s: cannot be read (0x%08X)\n", name, (unsigned int)result);
    return 1;
  }
  if ((value & ~changeable) != expected) {
    APPEND(out, "DIFF  %s: 0x%X, expected 0x%X\n", name, (unsigned int)value, (unsigned int)expected);
    return 1;
  }
  APPEND(out, "OK    %s: 0x%X%s\n", name, (unsigned int)value,
    value != expected ? ", with changes" : "");
  return 0;
}

static void report_power(char *out) {
  uint32_t status;
  const char *source;
  int result = read_number(VITACOMPANION_SYSCON_POWER_STATUS, 0, 0, &status);

  if (result < 0) {
    APPEND(out, "Power source: cannot be read (0x%08X)\n", (unsigned int)result);
    return;
  }
  switch (status >> 8 & 7) {
    case 0:
      source = status & 0x20 ? "power supply" : "battery";
      break;
    case 1:
      source = "computer";
      break;
    case 2:
    case 3:
      source = "charger";
      break;
    default:
      source = "other USB source, may not turn the console on";
      break;
  }
  APPEND(out, "Power source: %s (status 0x%X)\n", source, (unsigned int)status);
}

static void report_state(char *out) {
  uint32_t value;
  int result = read_number(VITACOMPANION_SYSCON_WAKE_FACTOR, 0, 2, &value);

  if (result < 0)
    APPEND(out, "Last power-on: cannot be read (0x%08X)\n", (unsigned int)result);
  else
    APPEND(out, "Last power-on: factor 0x%02X%s\n", (unsigned int)(value & 0x7F),
      value & 0x80 ? ", resumed" : "");

  result = read_number(VITACOMPANION_SYSCON_LOG, LOG_WATCHDOG_POWER_OFFS, 0, &value);
  if (result < 0)
    APPEND(out, "Watchdog power-offs: cannot be read (0x%08X)\n", (unsigned int)result);
  else
    APPEND(out, "Watchdog power-offs: %u\n", (unsigned int)value);

  report_power(out);
}

static void run_check(char *out) {
  uint32_t board;
  uint32_t version;
  uint32_t wake_mask;
  int differences = 0;
  int result = read_number(VITACOMPANION_SYSCON_BOARD, 0, 4, &board);

  if (result >= 0)
    result = read_number(VITACOMPANION_SYSCON_VERSION, 0, 4, &version);
  if (result < 0) {
    APPEND(out, "Error: Could not read Syscon (0x%08X).\n", (unsigned int)result);
    return;
  }

  wake_mask = syscon_stock_wake_mask(board);
  APPEND(out, "Console: %s, board 0x%08X, Syscon 0x%08X\n", model_name(board),
    (unsigned int)board, (unsigned int)version);

  if (wake_mask) {
    differences += check(out, "Battery default (0xD6)",
      VITACOMPANION_SYSCON_SETTINGS, SYSCON_BATTERY_VOLTAGE, 2, SYSCON_STOCK_BATTERY_VOLTAGE, 0);
    differences += check(out, "Wake mask, off (0x118)",
      VITACOMPANION_SYSCON_SETTINGS, SYSCON_WAKE_MASK_OFF, 4, wake_mask, SYSCON_WAKE_MASK_ALARM);
    differences += check(out, "Wake mask, suspend (0x120)",
      VITACOMPANION_SYSCON_SETTINGS, SYSCON_WAKE_MASK_SUSPEND, 4, SYSCON_STOCK_WAKE_MASK_SUSPEND, SYSCON_WAKE_MASK_ALARM);
    differences += check(out, "Demo mode (0x1A8)",
      VITACOMPANION_SYSCON_SETTINGS, SYSCON_DEMO_MODE, 2, 0, 0);
    differences += check(out, "Power-on setting (0x1AA)",
      VITACOMPANION_SYSCON_SETTINGS, SYSCON_POWER_ON, 2, 0, SYSCON_POWER_ON_BITS);
    differences += check(out, "Watchdog",
      VITACOMPANION_SYSCON_WATCHDOG, 0, 2, SYSCON_STOCK_WATCHDOG, 0);
  }

  report_state(out);

  if (!wake_mask)
    APPEND(out, "Result: STOP, this model is not covered. Do not change its settings.\n");
  else if (differences)
    APPEND(out, "Result: STOP, %d of 6 checks failed. Do not change the settings.\n", differences);
  else
    APPEND(out, "Result: everything is as expected.\n");
}

static void run_dump(char *out) {
  static const char digits[] = "0123456789ABCDEF";
  char *cursor = out;
  uint8_t data[16];
  unsigned int offset;
  unsigned int i;

  for (offset = 0; offset < VITACOMPANION_SYSCON_SETTINGS_SIZE; offset += sizeof(data)) {
    int result = vitaCompanionKernelSysconRead(VITACOMPANION_SYSCON_SETTINGS, offset, data, sizeof(data));

    /* Never half a backup. */
    if (result != (int)sizeof(data)) {
      snprintf(out, CMD_RESPONSE_MAX, "Error: Could not read the settings at 0x%03X (0x%08X).\n",
        offset, (unsigned int)result);
      return;
    }

    *cursor++ = digits[offset >> 8 & 0xF];
    *cursor++ = digits[offset >> 4 & 0xF];
    *cursor++ = digits[offset & 0xF];
    *cursor++ = ':';
    for (i = 0; i < sizeof(data); ++i) {
      *cursor++ = ' ';
      *cursor++ = digits[data[i] >> 4];
      *cursor++ = digits[data[i] & 0xF];
    }
    *cursor++ = '\n';
  }
  *cursor = '\0';
}

/* Which changes are there, as VITACOMPANION_SYSCON_* bits. */
static unsigned int changes_in(const vitacompanion_syscon_values *values) {
  unsigned int bits = 0;

  if (values->power_on & SYSCON_POWER_ON_CHARGER)
    bits |= VITACOMPANION_SYSCON_CHARGER;
  if (values->power_on & SYSCON_POWER_ON_CHARGE_HOLD)
    bits |= VITACOMPANION_SYSCON_CHARGE_HOLD;
  if (values->wake_mask_off & SYSCON_WAKE_MASK_ALARM)
    bits |= VITACOMPANION_SYSCON_ALARM_OFF;
  if (values->wake_mask_suspend & SYSCON_WAKE_MASK_ALARM)
    bits |= VITACOMPANION_SYSCON_ALARM_SUSPEND;
  return bits;
}

static void report_values(char *out, const char *name, const vitacompanion_syscon_values *values) {
  APPEND(out, "%s: 0x1AA=0x%04X 0x118=0x%08X 0x120=0x%08X\n", name, (unsigned int)values->power_on,
    (unsigned int)values->wake_mask_off, (unsigned int)values->wake_mask_suspend);
}

static void report_changes(char *out, const vitacompanion_syscon_values *values) {
  unsigned int present = changes_in(values);

  for (unsigned int i = 0; i < CHANGE_COUNT; ++i) {
    unsigned int found = present & changes[i].bits;

    APPEND(out, "%s: %s (%s)\n", changes[i].name,
      found == changes[i].bits ? "on" : found ? "partly on" : "off", changes[i].description);
  }
}

static bool parse_hex(const char **text, uint32_t *value) {
  unsigned int digits = 0;

  *value = 0;
  for (; **text && **text != ' '; ++*text, ++digits) {
    char c = **text;

    if (c >= '0' && c <= '9')
      *value = *value << 4 | (uint32_t)(c - '0');
    else if (c >= 'A' && c <= 'F')
      *value = *value << 4 | (uint32_t)(c - 'A' + 10);
    else
      return false;
  }
  if (**text)
    ++*text;
  return digits > 0 && digits <= 8;
}

/* The values from before the first change, if they are those of this console:
 * the file may come from another one. */
static bool read_backup(const vitacompanion_syscon_values *current, vitacompanion_syscon_values *backup) {
  char text[32];
  const char *cursor = text;

  return config_get(BACKUP_KEY, text, sizeof(text)) >= 0 &&
    parse_hex(&cursor, &backup->power_on) &&
    parse_hex(&cursor, &backup->wake_mask_off) &&
    parse_hex(&cursor, &backup->wake_mask_suspend) && !*cursor &&
    !((backup->power_on ^ current->power_on) & ~(uint32_t)SYSCON_POWER_ON_BITS) &&
    !((backup->wake_mask_off ^ current->wake_mask_off) & ~(uint32_t)SYSCON_WAKE_MASK_ALARM) &&
    !((backup->wake_mask_suspend ^ current->wake_mask_suspend) & ~(uint32_t)SYSCON_WAKE_MASK_ALARM);
}

static int write_backup(const vitacompanion_syscon_values *values) {
  char text[32];

  snprintf(text, sizeof(text), "%04X %08X %08X", (unsigned int)values->power_on,
    (unsigned int)values->wake_mask_off, (unsigned int)values->wake_mask_suspend);
  return config_set(BACKUP_KEY, text);
}

/* Reads the values and checks the layout: nothing is written without this. */
static bool read_current(char *out, vitacompanion_syscon_values *values) {
  vitacompanion_syscon_change change;
  int result = vitaCompanionKernelSysconChange(0, 0, &change);

  *values = change.before;
  if (result >= 0)
    return true;
  if (result == VITACOMPANION_SYSCON_ERROR_LAYOUT)
    APPEND(out, "Error: The settings are not as expected, run `syscon check`. Nothing was changed.\n");
  else
    APPEND(out, "Error: Could not read Syscon (0x%08X). Nothing was changed.\n", (unsigned int)result);
  return false;
}

static void run_show(char *out) {
  vitacompanion_syscon_values current;
  vitacompanion_syscon_values backup;

  if (!read_current(out, &current))
    return;
  report_changes(out, &current);
  report_values(out, "Now", &current);
  if (read_backup(&current, &backup))
    report_values(out, "Before the first change", &backup);
}

static void run_change(char *out, unsigned int bits, unsigned int values) {
  vitacompanion_syscon_change change;
  int result = vitaCompanionKernelSysconChange(bits, values, &change);

  if (result < 0)
    APPEND(out, "Error: The change failed (0x%08X). Run `syscon show`, then `syscon restore` if needed.\n", (unsigned int)result);
  else
    APPEND(out, result ? "Changed.\n" : "Nothing to change.\n");
  report_values(out, "Before", &change.before);
  report_values(out, "Now", &change.after);
}

static void run_enable(char *out, unsigned int bits, bool enable) {
  vitacompanion_syscon_values current;
  vitacompanion_syscon_values backup;

  if (!read_current(out, &current))
    return;
  if (!read_backup(&current, &backup)) {
    int result = write_backup(&current);

    if (result >= 0) {
      sceIoSync("ur0:", 0);
      if (!read_backup(&current, &backup))
        result = -1;
    }
    if (result < 0) {
      APPEND(out, "Error: Could not save the old values (0x%08X). Nothing was changed.\n", (unsigned int)result);
      return;
    }
  }
  run_change(out, bits, enable ? bits : 0);
}

static void run_restore(char *out) {
  vitacompanion_syscon_values current;
  vitacompanion_syscon_values backup;

  if (!read_current(out, &current))
    return;
  if (!read_backup(&current, &backup)) {
    APPEND(out, "Error: No old values were saved for this console. Nothing was changed.\n");
    return;
  }
  run_change(out, VITACOMPANION_SYSCON_CHANGES, changes_in(&backup));
}

static unsigned int parse_changes(char **arg_list, size_t arg_count) {
  unsigned int bits = 0;

  for (size_t i = 2; i < arg_count; ++i) {
    unsigned int j;

    for (j = 0; j < CHANGE_COUNT && strcmp(arg_list[i], changes[j].name); ++j)
      ;
    if (j == CHANGE_COUNT)
      return 0;
    bits |= changes[j].bits;
  }
  return bits;
}

bool validate_syscon(char **arg_list, size_t arg_count, char *res_msg) {
  const char *action = arg_list[1];

  if (!strcmp(action, "enable") || !strcmp(action, "disable")) {
    if (parse_changes(arg_list, arg_count))
      return true;
    strcpy(res_msg, "Error: give one or more of 'charger', 'chargehold' and 'alarm'\n");
    return false;
  }
  if (arg_count == 2 && (!strcmp(action, "check") || !strcmp(action, "dump") ||
      !strcmp(action, "show") || !strcmp(action, "restore")))
    return true;
  strcpy(res_msg, "Error: param should be 'check', 'dump', 'show', 'enable', 'disable' or 'restore'\n");
  return false;
}

void cmd_syscon(char **arg_list, size_t arg_count, char *res_msg) {
  const char *action = arg_list[1];

  res_msg[0] = '\0';
  /* An older kernel module has other functions. */
  if (vitaCompanionKernelGetApiVersion() != VITACOMPANION_KERNEL_ABI_VERSION) {
    strcpy(res_msg, "Error: The kernel module is another version. Update both and reboot.\n");
    return;
  }
  if (!strcmp(action, "dump"))
    run_dump(res_msg);
  else if (!strcmp(action, "check"))
    run_check(res_msg);
  else if (!strcmp(action, "show"))
    run_show(res_msg);
  else if (!strcmp(action, "restore"))
    run_restore(res_msg);
  else
    run_enable(res_msg, parse_changes(arg_list, arg_count), !strcmp(action, "enable"));
}
