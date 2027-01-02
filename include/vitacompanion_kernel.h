#pragma once

#include <stdint.h>

#define VITACOMPANION_KERNEL_ABI_VERSION 7
#define VITACOMPANION_KERNEL_MODULE_NAME "vitacompanion_kernel"
/* This syscall lost its fifth, stack-passed argument on device. */
#define VITACOMPANION_TOUCH_ACTIVE_FLAG 0x100

int vitaCompanionKernelGetApiVersion(void);
int vitaCompanionKernelSetButtons(uint32_t buttons, int pressed);
int vitaCompanionKernelGetPlayer2(void);
int vitaCompanionKernelSetAnalog(int stick, int x, int y, int active);
int vitaCompanionKernelSetTouch(int port, int slot_and_active, int x, int y);
int vitaCompanionKernelReset(void);
int vitaCompanionKernelSetPanel(int on);
/* When the power button only turns the screen off. */
#define VITACOMPANION_BUTTON_ON_BATTERY 1
#define VITACOMPANION_BUTTON_ON_CHARGE 2
/* To be called every second. */
int vitaCompanionKernelPollScreen(int button_only_screen);
int vitaCompanionKernelRequestReboot(void);
int vitaCompanionKernelForceReboot(void);
int vitaCompanionKernelRecordStart(void);
int vitaCompanionKernelRecordStop(void *recording, uint32_t capacity);

/* The settings as one number, for the page in the Settings app: each has this many
 * bits, in the order of src/settings.c. */
#define VITACOMPANION_SETTINGS 6
#define VITACOMPANION_SETTING_BITS 2
#define VITACOMPANION_SETTING_MASK 3
/* The page: what they are, or negative if not known yet. Changes them first if
 * the value is not negative. */
int vitaCompanionKernelSettings(int value);
/* VitaCompanion, every second: what they are. Returns what they should be, or -1
 * if that was not changed. */
int vitaCompanionKernelSettingsPoll(int value);

/* Longest path of the user of a module, with its NUL. */
#define VITACOMPANION_MODULE_USER_SIZE 128
#define VITACOMPANION_MODULE_ERROR_NOT_FOUND ((int)0x80AA0101)
#define VITACOMPANION_MODULE_ERROR_PROTECTED ((int)0x80AA0102)
#define VITACOMPANION_MODULE_ERROR_IN_USE ((int)0x80AA0103)
/* In use as well, but only found after its module_stop. */
#define VITACOMPANION_MODULE_ERROR_STOPPED ((int)0x80AA0104)
#define VITACOMPANION_MODULE_ERROR_REFUSED ((int)0x80AA0105)
#define VITACOMPANION_MODULE_ERROR_START ((int)0x80AA0106)
#define VITACOMPANION_MODULE_ERROR_BUSY ((int)0x80AA0107)
#define VITACOMPANION_MODULE_ERROR_TIMEOUT ((int)0x80AA0108)
#define VITACOMPANION_MODULE_ERROR_FULL ((int)0x80AA0109)

/* The UID of the module, or 0 if it has already unloaded itself. */
int vitaCompanionKernelLoadModule(int pid, const char *path);
int vitaCompanionKernelUnloadModule(int pid, const char *module, char *user);
/* Disabling returns 1 if the module was enabled. */
int vitaCompanionKernelAutoloadModule(const char *module, int enable);

/* What vitaCompanionKernelSysconRead reads. None of it changes anything. */
#define VITACOMPANION_SYSCON_SETTINGS 0 /* offset: in the settings */
#define VITACOMPANION_SYSCON_BOARD 1
#define VITACOMPANION_SYSCON_VERSION 2
#define VITACOMPANION_SYSCON_WAKE_FACTOR 3
#define VITACOMPANION_SYSCON_WATCHDOG 4
#define VITACOMPANION_SYSCON_POWER_STATUS 5
#define VITACOMPANION_SYSCON_LOG 6 /* offset: the number of the counter */
#define VITACOMPANION_SYSCON_MAX_READ 24
#define VITACOMPANION_SYSCON_SETTINGS_SIZE 0x3F0
#define VITACOMPANION_SYSCON_ERROR_ARGUMENT ((int)0x80AA0201)
#define VITACOMPANION_SYSCON_ERROR_REPLY ((int)0x80AA0202)

/* The bytes read, or an error. */
int vitaCompanionKernelSysconRead(int item, unsigned int offset, void *buffer,
    unsigned int size);

/* What vitaCompanionKernelSysconChange can change, and nothing else. */
#define VITACOMPANION_SYSCON_CHARGER 1 /* a charger turns the console on */
#define VITACOMPANION_SYSCON_CHARGE_HOLD 2 /* a computer does not wake it */
#define VITACOMPANION_SYSCON_ALARM_OFF 4 /* the alarm wakes it: sessions */
#define VITACOMPANION_SYSCON_ALARM_SUSPEND 8 /* started from off, or not */
#define VITACOMPANION_SYSCON_CHANGES 15
#define VITACOMPANION_SYSCON_ERROR_LAYOUT ((int)0x80AA0203)
#define VITACOMPANION_SYSCON_ERROR_VERIFY ((int)0x80AA0204)
#define VITACOMPANION_SYSCON_ERROR_BUSY ((int)0x80AA0205)

typedef struct
{
    uint32_t power_on;          /* 16 bits at 0x1AA */
    uint32_t wake_mask_off;     /* at 0x118 */
    uint32_t wake_mask_suspend; /* at 0x120 */
} vitacompanion_syscon_values;

typedef struct
{
    vitacompanion_syscon_values before;
    vitacompanion_syscon_values after;
} vitacompanion_syscon_change;

/* Gives the changes in bits the state that they have in values, in Syscon's
 * flash, if its settings are the ones that were studied. Without bits, only
 * checks and reads them. Returns 1 if it wrote, 0 if there was no need. */
int vitaCompanionKernelSysconChange(unsigned int bits, unsigned int values,
    vitacompanion_syscon_change *change);

/* For vitaCompanionKernelRecoverSet: what stays on. */
#define VITACOMPANION_RECOVER_FREEZE 1 /* an alarm after a total freeze */
/* Stuck threads, stuck storage and a dead shell. */
#define VITACOMPANION_RECOVER_CRASH 2
/* The alarm started this session: SceShell must not turn the console off. */
#define VITACOMPANION_RECOVER_KEEP_ON 4
/* Only from vitaCompanionKernelRecoverState. */
#define VITACOMPANION_RECOVER_STARTED 0x10 /* set at least once since boot */
#define VITACOMPANION_RECOVER_SHELL 0x20 /* a dead shell is handled */
#define VITACOMPANION_RECOVER_RETAIL_CP 0x40 /* left to retail-cp */
#define VITACOMPANION_RECOVER_ALARM_FAILED 0x80 /* the last alarm */
#define VITACOMPANION_RECOVER_TIMER_FAILED 0x100
#define VITACOMPANION_RECOVER_LOW_BATTERY 0x200 /* nothing turns it on */
#define VITACOMPANION_RECOVER_STORAGE 0x400 /* stuck storage is noticed */
#define VITACOMPANION_RECOVER_ERROR_ARGUMENT ((int)0x80AA0301)
#define VITACOMPANION_RECOVER_ERROR_MODEL ((int)0x80AA0302)
#define VITACOMPANION_RECOVER_ERROR_BUSY ((int)0x80AA0303)

int vitaCompanionKernelRecoverSet(unsigned int flags);
int vitaCompanionKernelRecoverState(void);

#define VITACOMPANION_USB_MAX_TRANSFER (64 * 1024)
/* The console sends pieces of 5 KiB: see docs/usb.md. */
#define VITACOMPANION_USB_MAX_SEND (8 * 1024)
#define VITACOMPANION_USB_ACTIVE 1
#define VITACOMPANION_USB_CONNECTED 2
#define VITACOMPANION_USB_ERROR_NOT_CONNECTED ((int)0x80AA0001)
#define VITACOMPANION_USB_ERROR_TIMEOUT ((int)0x80AA0002)

int vitaCompanionKernelUsbStart(void);
int vitaCompanionKernelUsbStop(void);
int vitaCompanionKernelUsbState(void);
int vitaCompanionKernelUsbRead(void *buffer, unsigned int size,
    unsigned int timeout_us);
int vitaCompanionKernelUsbWrite(const void *buffer, unsigned int size,
    unsigned int timeout_us);
