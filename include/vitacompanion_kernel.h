#pragma once

#include <stdint.h>

#define VITACOMPANION_KERNEL_ABI_VERSION 5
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
int vitaCompanionKernelRequestReboot(void);
int vitaCompanionKernelForceReboot(void);
int vitaCompanionKernelRecordStart(void);
int vitaCompanionKernelRecordStop(void *recording, uint32_t capacity);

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
