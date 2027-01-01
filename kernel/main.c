#include <vitacompanion_input.h>
#include <vitacompanion_kernel.h>

#include "touch_patch.h"
#include "button.h"
#include "input_wake.h"
#include "module.h"
#include "panel.h"
#include "reboot.h"
#include "recover.h"
#include "recording.h"
#include "syscon.h"
#include "usb.h"

#include <psp2kern/ctrl.h>
#include <psp2kern/kernel/cpu.h>
#include <psp2kern/kernel/modulemgr.h>
#include <psp2kern/kernel/suspend.h>
#include <psp2kern/kernel/sysmem/data_transfers.h>
#include <psp2kern/kernel/threadmgr.h>
#include <psp2kern/kernel/threadmgr/event_flags.h>
#include <stdint.h>
#include <taihen.h>

#define CTRL_REFRESH_US (8 * 1000)
#define CTRL_EMULATION_SAMPLES 32
#define TOUCH_EXT_MAX_BUFFERS 64
#define SCE_TOUCH_USER_LIBRARY_NID 0x3E4F4A81
#define SCE_TOUCH_PEEK_REGION_EXT_NID 0x2CF6D7E2
#define SCE_TOUCH_READ_REGION_EXT_NID 0x9F0ACAF9
#define USER_BUTTON_MASK 0x0000FFFF

int vitacompanion_ctrl_get_active_process(SceUID *pid);

typedef struct {
    int active;
    uint8_t x;
    uint8_t y;
} analog_state;

static SceUID state_mutex = -1;
static SceUID ctrl_thread_id = -1;
static SceUID ctrl_wake_flag = -1;
static volatile int ctrl_thread_running;
static volatile int record_requested;
static volatile int record_poll_state;
static int record_saved_mode;
static recording_state recorded;
static SceUID record_touch_pid[2] = {-1, -1};
static uint64_t record_touch_timestamp[2];
static recording_clock record_touch_clock[2];
static uint32_t button_state;
static uint32_t button_state_p2; /* second player: read by apps with vitaCompanionKernelGetPlayer2 */
static analog_state analog_states[2];
static vitacompanion_touch_point
    touch_states[2][VITACOMPANION_TOUCH_SLOTS];

static SceUID touch_hook_ids[4] = {-1, -1, -1, -1};
static SceUID touch_ext_hook_ids[2] = {-1, -1};
static tai_hook_ref_t touch_peek_ref;
static tai_hook_ref_t touch_peek_region_ref;
static tai_hook_ref_t touch_read_ref;
static tai_hook_ref_t touch_read_region_ref;
static tai_hook_ref_t touch_peek_region_ext_ref;
static tai_hook_ref_t touch_read_region_ext_ref;

static void state_lock(void)
{
    if (state_mutex >= 0)
        ksceKernelLockMutex(state_mutex, 1, NULL);
}

static void state_unlock(void)
{
    if (state_mutex >= 0)
        ksceKernelUnlockMutex(state_mutex, 1);
}

void vitacompanion_input_wake(void)
{
    if (ctrl_wake_flag >= 0)
        ksceKernelSetEventFlag(ctrl_wake_flag, 1);
}

static void clear_state(void)
{
    int port;
    int slot;

    button_state = 0;
    button_state_p2 = 0;
    for (port = 0; port < 2; ++port)
    {
        analog_states[port].active = 0;
        analog_states[port].x = VITACOMPANION_ANALOG_CENTER;
        analog_states[port].y = VITACOMPANION_ANALOG_CENTER;
    }

    for (port = 0; port < 2; ++port)
    {
        for (slot = 0; slot < VITACOMPANION_TOUCH_SLOTS; ++slot)
        {
            touch_states[port][slot].active = 0;
            touch_states[port][slot].x = 0;
            touch_states[port][slot].y = 0;
        }
    }
}

static void reset_ctrl_emulation(void)
{
    ksceCtrlSetButtonEmulation(0, 0, 0, 0, CTRL_EMULATION_SAMPLES);
    ksceCtrlSetAnalogEmulation(0, 0,
        VITACOMPANION_ANALOG_CENTER, VITACOMPANION_ANALOG_CENTER,
        VITACOMPANION_ANALOG_CENTER, VITACOMPANION_ANALOG_CENTER,
        VITACOMPANION_ANALOG_CENTER, VITACOMPANION_ANALOG_CENTER,
        VITACOMPANION_ANALOG_CENTER, VITACOMPANION_ANALOG_CENTER, 0);
}

static void poll_recording(void)
{
    SceCtrlData pad;
    uint8_t sticks[4];
    int result;

    if (record_requested != 1) {
        if (record_poll_state == 1) {
            int mode;
            if (ksceCtrlGetSamplingMode(&mode) >= 0 &&
                mode == SCE_CTRL_MODE_ANALOG_WIDE)
                ksceCtrlSetSamplingMode(record_saved_mode);
        }
        record_poll_state = 0;
        return;
    }
    if (record_poll_state == 0) {
        result = ksceCtrlGetSamplingMode(&record_saved_mode);
        if (result >= 0)
            result = ksceCtrlSetSamplingMode(SCE_CTRL_MODE_ANALOG_WIDE);
        state_lock();
        if (result < 0) {
            record_poll_state = VITACOMPANION_RECORD_ERROR_INPUT;
            record_requested = 0;
            state_unlock();
            return;
        }
        recording_begin(&recorded, (uint64_t)ksceKernelGetSystemTimeWide());
        record_touch_pid[0] = record_touch_pid[1] = -1;
        record_touch_timestamp[0] = record_touch_timestamp[1] = 0;
        record_poll_state = 1;
        state_unlock();
    }
    result = ksceCtrlPeekBufferPositive(0, &pad, 1);
    state_lock();
    if (record_requested == 1 && record_poll_state == 1) {
        if (result < 1)
            recorded.output.error = VITACOMPANION_RECORD_ERROR_INPUT;
        else {
            sticks[0] = pad.lx;
            sticks[1] = pad.ly;
            sticks[2] = pad.rx;
            sticks[3] = pad.ry;
            recording_control(&recorded,
                (uint64_t)ksceKernelGetSystemTimeWide(), pad.buttons, sticks);
        }
    }
    state_unlock();
}

static void record_touch_samples(unsigned int port,
    const SceTouchData *data, unsigned int count)
{
    recording_contact contacts[VITACOMPANION_TOUCH_SLOTS];
    unsigned int i, j;
    uint64_t now_us;
    SceUID pid;
    SceUID active_pid;

    if (record_requested != 1 || record_poll_state != 1 || port > 1 ||
        !data || count > TOUCH_EXT_MAX_BUFFERS)
        return;
    pid = ksceKernelGetProcessId();
    if (vitacompanion_ctrl_get_active_process(&active_pid) < 0 || pid != active_pid)
        return;
    state_lock();
    now_us = (uint64_t)ksceKernelGetSystemTimeWide();
    for (i = 0; record_requested == 1 && i < count; ++i) {
        const SceTouchData *sample = &data[i];
        uint64_t sample_us;

        /* Only the foreground input process is observed. Background readers
         * can receive empty, filtered copies of the very same touch frame. */
        if (pid != record_touch_pid[port]) {
            if (!sample->reportNum)
                continue;
            record_touch_pid[port] = pid;
            record_touch_timestamp[port] = 0;
            record_touch_clock[port].sample_us = data[count - 1].timeStamp;
            record_touch_clock[port].system_us = now_us;
        }
        if (sample->timeStamp <= record_touch_timestamp[port])
            continue;
        record_touch_timestamp[port] = sample->timeStamp;
        sample_us = recording_sample_time(&record_touch_clock[port],
            sample->timeStamp, now_us);
        if (sample_us < recorded.start_us)
            continue;
        if (sample->reportNum > VITACOMPANION_TOUCH_SLOTS) {
            recorded.output.error = VITACOMPANION_RECORD_ERROR_INPUT;
            break;
        }
        for (j = 0; j < sample->reportNum; ++j) {
            contacts[j].active = 1;
            contacts[j].id = sample->report[j].id;
            contacts[j].x = (uint16_t)sample->report[j].x;
            contacts[j].y = (uint16_t)sample->report[j].y;
        }
        recording_touch(&recorded, sample_us, port,
            contacts, sample->reportNum);
    }
    state_unlock();
}

static int ctrl_thread(unsigned int args, void *argp)
{
    uint64_t panel_checked = 0;
    uint32_t last_buttons = 0;
    int analog_was_active = 0;
    int pc_was_there = 0;

    (void)args;
    (void)argp;

    while (ctrl_thread_running)
    {
        uint32_t buttons;
        analog_state left;
        analog_state right;
        int analog_active;
        int panel_busy, button_busy;
        uint64_t now;
        int pc_is_there = vitacompanion_usb_connected();

        /* With vitastream owning the port there is no detach call here. */
        if (pc_was_there && !pc_is_there)
        {
            usb_input_lost = 1;
            vitacompanion_usb_connection_lost();
        }
        pc_was_there = pc_is_there;

        poll_recording();
        state_lock();
        if (usb_input_lost)
        {
            usb_input_lost = 0;
            vitacompanion_panel_request(1);
            clear_state();
        }
        buttons = button_state;
        left = analog_states[VITACOMPANION_STICK_LEFT];
        right = analog_states[VITACOMPANION_STICK_RIGHT];
        state_unlock();

        if (buttons != 0 || last_buttons != 0)
        {
            ksceCtrlSetButtonEmulation(
                0, 0, buttons & USER_BUTTON_MASK, buttons,
                CTRL_EMULATION_SAMPLES);
        }
        last_buttons = buttons;

        analog_active = left.active || right.active;
        if (analog_active)
        {
            uint8_t lx = left.active ? left.x : VITACOMPANION_ANALOG_CENTER;
            uint8_t ly = left.active ? left.y : VITACOMPANION_ANALOG_CENTER;
            uint8_t rx = right.active ? right.x : VITACOMPANION_ANALOG_CENTER;
            uint8_t ry = right.active ? right.y : VITACOMPANION_ANALOG_CENTER;

            ksceCtrlSetAnalogEmulation(
                0, 0, lx, ly, rx, ry, lx, ly, rx, ry,
                CTRL_EMULATION_SAMPLES);
        }
        else if (analog_was_active)
        {
            ksceCtrlSetAnalogEmulation(0, 0,
                VITACOMPANION_ANALOG_CENTER,
                VITACOMPANION_ANALOG_CENTER,
                VITACOMPANION_ANALOG_CENTER,
                VITACOMPANION_ANALOG_CENTER,
                VITACOMPANION_ANALOG_CENTER,
                VITACOMPANION_ANALOG_CENTER,
                VITACOMPANION_ANALOG_CENTER,
                VITACOMPANION_ANALOG_CENTER, 0);
        }
        analog_was_active = analog_active;

        now = ksceKernelGetSystemTimeWide();
        button_busy = vitacompanion_button_update(now);
        panel_busy = vitacompanion_panel_update();
        if (!vitacompanion_panel_is_off())
            panel_checked = now;
        else if (now - panel_checked >= vitacompanion_panel_interval())
        {
            vitacompanion_panel_keep_off();
            panel_checked = now;
        }

        /* The emulated input has to be renewed, and a recording or the USB
         * connection watched. Otherwise there is nothing to do before the
         * next change: do not use the battery for it. */
        if (buttons != 0 || analog_active || panel_busy || button_busy ||
            record_requested || record_poll_state != 0 ||
            vitacompanion_usb_active() || usb_input_lost)
            ksceKernelDelayThread(CTRL_REFRESH_US);
        else
        {
            SceUInt timeout = vitacompanion_panel_interval();

            ksceKernelWaitEventFlag(ctrl_wake_flag, 1,
                SCE_EVENT_WAITOR | SCE_EVENT_WAITCLEAR, NULL,
                vitacompanion_panel_is_off() ? &timeout : NULL);
        }
    }

    record_requested = 0;
    poll_recording();
    reset_ctrl_emulation();
    ksceKernelExitDeleteThread(0);
    return 0;
}

static int snapshot_touch_points(unsigned int port,
    vitacompanion_touch_point points[VITACOMPANION_TOUCH_SLOTS])
{
    int active = 0;
    int slot;

    if (port > VITACOMPANION_TOUCH_REAR || !points)
        return 0;

    state_lock();
    for (slot = 0; slot < VITACOMPANION_TOUCH_SLOTS; ++slot)
    {
        points[slot] = touch_states[port][slot];
        active |= points[slot].active;
    }
    state_unlock();

    return active;
}

static unsigned int patch_touch_data(unsigned int port, SceTouchData *data,
    unsigned int count)
{
    vitacompanion_touch_point points[VITACOMPANION_TOUCH_SLOTS];
    unsigned int injected;

    record_touch_samples(port, data, count);
    if (!snapshot_touch_points(port, points))
        return 0;

    injected = vitacompanion_patch_touch_data(port, data, count, points);
    if (injected != 0)
        ksceKernelPowerTick(SCE_KERNEL_POWER_TICK_DEFAULT);
    return injected;
}

static unsigned int patch_user_touch_data(unsigned int port,
    SceTouchData *user_data, unsigned int count)
{
    vitacompanion_touch_point points[VITACOMPANION_TOUCH_SLOTS];
    SceTouchData sample;
    unsigned int buffer_index;
    unsigned int injected = 0;

    if (!user_data || count == 0 || count > TOUCH_EXT_MAX_BUFFERS)
        return 0;

    if (!snapshot_touch_points(port, points) && !record_requested)
        return 0;

    for (buffer_index = 0; buffer_index < count; ++buffer_index)
    {
        SceTouchData *user_sample = &user_data[buffer_index];
        unsigned int sample_injected;

        if (ksceKernelCopyFromUser(
                &sample, user_sample, sizeof(sample)) < 0)
            break;

        record_touch_samples(port, &sample, 1);

        sample_injected = vitacompanion_patch_touch_data(
            port, &sample, 1, points);
        if (sample_injected == 0)
            continue;

        if (ksceKernelCopyToUser(
                user_sample, &sample, sizeof(sample)) < 0)
            break;
        injected += sample_injected;
    }

    if (injected != 0)
        ksceKernelPowerTick(SCE_KERNEL_POWER_TICK_DEFAULT);
    return injected;
}

static int touch_peek_hook(unsigned int port, SceTouchData *data,
    unsigned int count)
{
    int result = TAI_CONTINUE(int, touch_peek_ref, port, data, count);

    if (result > 0)
        patch_touch_data(port, data, (unsigned int)result);
    return result;
}

static int touch_peek_region_hook(unsigned int port, SceTouchData *data,
    unsigned int count, int region)
{
    int result = TAI_CONTINUE(int, touch_peek_region_ref,
        port, data, count, region);

    if (result > 0)
        patch_touch_data(port, data, (unsigned int)result);
    return result;
}

static int touch_read_hook(unsigned int port, SceTouchData *data,
    unsigned int count)
{
    int result = TAI_CONTINUE(int, touch_read_ref, port, data, count);

    if (result > 0)
        patch_touch_data(port, data, (unsigned int)result);
    return result;
}

static int touch_read_region_hook(unsigned int port, SceTouchData *data,
    unsigned int count, int region)
{
    int result = TAI_CONTINUE(int, touch_read_region_ref,
        port, data, count, region);

    if (result > 0)
        patch_touch_data(port, data, (unsigned int)result);
    return result;
}

static int touch_peek_region_ext_hook(unsigned int port, SceTouchData *data,
    unsigned int count, int region)
{
    int result = TAI_CONTINUE(int, touch_peek_region_ext_ref,
        port, data, count, region);

    if (result > 0)
        patch_user_touch_data(port, data, (unsigned int)result);
    return result;
}

static int touch_read_region_ext_hook(unsigned int port, SceTouchData *data,
    unsigned int count, int region)
{
    int result = TAI_CONTINUE(int, touch_read_region_ext_ref,
        port, data, count, region);

    if (result > 0)
        patch_user_touch_data(port, data, (unsigned int)result);
    return result;
}

static void install_touch_ext_hooks(const char *module_name)
{
    static const uint32_t nids[2] = {
        SCE_TOUCH_PEEK_REGION_EXT_NID,
        SCE_TOUCH_READ_REGION_EXT_NID
    };
    static const void *functions[2] = {
        touch_peek_region_ext_hook,
        touch_read_region_ext_hook
    };
    tai_hook_ref_t *refs[2] = {
        &touch_peek_region_ext_ref,
        &touch_read_region_ext_ref
    };
    int i;

    for (i = 0; i < 2; ++i)
    {
        touch_ext_hook_ids[i] = taiHookFunctionExportForKernel(
            KERNEL_PID, refs[i], module_name, SCE_TOUCH_USER_LIBRARY_NID,
            nids[i], functions[i]);
    }
}

static void release_touch_hooks(void)
{
    tai_hook_ref_t *driver_refs[] = {
        &touch_peek_ref,
        &touch_peek_region_ref,
        &touch_read_ref,
        &touch_read_region_ref
    };
    tai_hook_ref_t *ext_refs[] = {
        &touch_peek_region_ext_ref,
        &touch_read_region_ext_ref
    };
    int i;

    for (i = 1; i >= 0; --i)
    {
        if (touch_ext_hook_ids[i] >= 0)
            taiHookReleaseForKernel(touch_ext_hook_ids[i], *ext_refs[i]);
        touch_ext_hook_ids[i] = -1;
    }

    for (i = 3; i >= 0; --i)
    {
        if (touch_hook_ids[i] >= 0)
        {
            taiHookReleaseForKernel(touch_hook_ids[i], *driver_refs[i]);
            touch_hook_ids[i] = -1;
        }
    }
}

static int install_touch_hooks(void)
{
    static const uint32_t nids[4] = {
        0xBAD1960B,
        0x9B3F7207,
        0x70C8AACE,
        0x9A91F624
    };
    static const void *functions[4] = {
        touch_peek_hook,
        touch_peek_region_hook,
        touch_read_hook,
        touch_read_region_hook
    };
    tai_hook_ref_t *refs[4] = {
        &touch_peek_ref,
        &touch_peek_region_ref,
        &touch_read_ref,
        &touch_read_region_ref
    };
    tai_module_info_t info;
    const char *module_name = "SceTouch";
    int i;

    info.size = sizeof(info);
    if (taiGetModuleInfoForKernel(KERNEL_PID, module_name, &info) < 0)
    {
        module_name = "SceTouchDummy";
        info.size = sizeof(info);
        if (taiGetModuleInfoForKernel(KERNEL_PID, module_name, &info) < 0)
            return -1;
    }

    for (i = 0; i < 4; ++i)
    {
        touch_hook_ids[i] = taiHookFunctionExportForKernel(
            KERNEL_PID, refs[i], module_name, TAI_ANY_LIBRARY,
            nids[i], functions[i]);
        if (touch_hook_ids[i] < 0)
        {
            int result = touch_hook_ids[i];
            release_touch_hooks();
            return result;
        }
    }

    install_touch_ext_hooks(module_name);

    return 0;
}

int vitaCompanionKernelGetApiVersion(void)
{
    return VITACOMPANION_KERNEL_ABI_VERSION;
}

int vitaCompanionKernelSetButtons(uint32_t buttons, int pressed)
{
    /* VITACOMPANION_BUTTON_P2 marks buttons of the second player. */
    uint32_t *state = (buttons & VITACOMPANION_BUTTON_P2) ? &button_state_p2 : &button_state;
    uint32_t sys;

    buttons &= ~VITACOMPANION_BUTTON_P2;
    ENTER_SYSCALL(sys);
    state_lock();
    if (pressed)
        *state |= buttons;
    else
        *state &= ~buttons;
    state_unlock();
    vitacompanion_input_wake();
    EXIT_SYSCALL(sys);
    return 0;
}

/* The second player's buttons (SCE_CTRL_* bits). A handheld Vita has no
 * controller port 1 to emulate (only PS TV mode does), so apps that support
 * a second player ask for it here. */
int vitaCompanionKernelGetPlayer2(void)
{
    /* One aligned 32-bit read: no lock and no kernel call, so a game can ask
     * every frame without entering the syscall stack. */
    return (int)*(volatile uint32_t *)&button_state_p2;
}

int vitaCompanionKernelSetAnalog(int stick, int x, int y, int active)
{
    uint32_t sys;

    if (stick < VITACOMPANION_STICK_LEFT ||
        stick > VITACOMPANION_STICK_RIGHT ||
        x < 0 || x > 255 || y < 0 || y > 255)
        return -1;

    ENTER_SYSCALL(sys);
    state_lock();
    analog_states[stick].active = active != 0;
    analog_states[stick].x = active
        ? (uint8_t)x : VITACOMPANION_ANALOG_CENTER;
    analog_states[stick].y = active
        ? (uint8_t)y : VITACOMPANION_ANALOG_CENTER;
    state_unlock();
    vitacompanion_input_wake();
    EXIT_SYSCALL(sys);
    return 0;
}

int vitaCompanionKernelSetTouch(int port, int slot_and_active, int x, int y)
{
    int slot = slot_and_active & 0xff;
    int active = (slot_and_active & VITACOMPANION_TOUCH_ACTIVE_FLAG) != 0;
    uint32_t sys;

    if (port < VITACOMPANION_TOUCH_FRONT ||
        port > VITACOMPANION_TOUCH_REAR ||
        (slot_and_active & ~0x103) != 0 ||
        slot < 0 ||
        slot >= VITACOMPANION_TOUCH_SLOTS ||
        x < 0 || x > VITACOMPANION_TOUCH_MAX_X ||
        y < 0 || y > VITACOMPANION_TOUCH_MAX_Y)
        return -1;

    ENTER_SYSCALL(sys);
    state_lock();
    touch_states[port][slot].active = active != 0;
    touch_states[port][slot].x = (uint16_t)x;
    touch_states[port][slot].y = (uint16_t)y;
    state_unlock();
    EXIT_SYSCALL(sys);
    return 0;
}

int vitaCompanionKernelReset(void)
{
    uint32_t sys;

    ENTER_SYSCALL(sys);
    state_lock();
    clear_state();
    state_unlock();
    EXIT_SYSCALL(sys);
    return 0;
}

int vitaCompanionKernelSetPanel(int on)
{
    uint32_t sys;

    ENTER_SYSCALL(sys);
    vitacompanion_panel_request(on);
    vitacompanion_input_wake();
    EXIT_SYSCALL(sys);
    return 0;
}

int vitaCompanionKernelPollScreen(int button_only_screen)
{
    uint32_t sys;

    ENTER_SYSCALL(sys);
    vitacompanion_button_only_screen = button_only_screen;
    vitacompanion_panel_idle();
    EXIT_SYSCALL(sys);
    return 0;
}

static volatile int settings = -1;
static volatile int settings_wanted = -1;

int vitaCompanionKernelSettings(int value)
{
    if (value >= 0)
    {
        settings = value;
        __atomic_store_n(&settings_wanted, value, __ATOMIC_RELEASE);
    }
    return settings;
}

int vitaCompanionKernelSettingsPoll(int value)
{
    int wanted = __atomic_exchange_n(&settings_wanted, -1, __ATOMIC_ACQ_REL);

    if (wanted < 0)
        settings = value;
    return wanted;
}

int vitaCompanionKernelRequestReboot(void)
{
    return vitacompanion_reboot_request_power_event();
}

int vitaCompanionKernelForceReboot(void)
{
    return vitacompanion_reboot_force_syscon();
}

int vitaCompanionKernelSysconRead(int item, unsigned int offset, void *buffer,
    unsigned int size)
{
    uint8_t data[VITACOMPANION_SYSCON_MAX_READ];
    uint32_t sys;
    int result;

    ENTER_SYSCALL(sys);
    result = vitacompanion_syscon_read(item, offset, data, size);
    if (result > 0)
    {
        int copied = ksceKernelCopyToUser(buffer, data, result);

        if (copied < 0)
            result = copied;
    }
    EXIT_SYSCALL(sys);
    return result;
}

int vitaCompanionKernelSysconChange(unsigned int bits, unsigned int values,
    vitacompanion_syscon_change *change)
{
    vitacompanion_syscon_change data;
    uint32_t sys;
    int copied;
    int result;

    ENTER_SYSCALL(sys);
    result = vitacompanion_syscon_apply(bits, values, &data);
    /* Also after an error: it says what was there before. */
    copied = ksceKernelCopyToUser(change, &data, sizeof(data));
    if (result >= 0 && copied < 0)
        result = copied;
    EXIT_SYSCALL(sys);
    return result;
}

int vitaCompanionKernelRecoverSet(unsigned int flags)
{
    uint32_t sys;
    int result;

    ENTER_SYSCALL(sys);
    result = vitacompanion_recover_set(flags);
    EXIT_SYSCALL(sys);
    return result;
}

int vitaCompanionKernelRecoverState(void)
{
    uint32_t sys;
    int result;

    ENTER_SYSCALL(sys);
    result = vitacompanion_recover_state();
    EXIT_SYSCALL(sys);
    return result;
}

int vitaCompanionKernelRecordStart(void)
{
    unsigned int waited;
    int result;

    state_lock();
    if (record_requested || record_poll_state != 0) {
        state_unlock();
        return VITACOMPANION_RECORD_ERROR_BUSY;
    }
    record_requested = 1;
    state_unlock();
    vitacompanion_input_wake();
    for (waited = 0; waited < 500 && record_poll_state == 0; ++waited)
        ksceKernelDelayThread(1000);
    state_lock();
    result = record_poll_state == 1 ? 0 : VITACOMPANION_RECORD_ERROR_INPUT;
    if (result < 0)
        record_requested = 0;
    state_unlock();
    return result;
}

int vitaCompanionKernelRecordStop(void *output, uint32_t capacity)
{
    int result;

    if (output && capacity < sizeof(recorded.output))
        return VITACOMPANION_RECORD_ERROR_INPUT;
    state_lock();
    if (record_requested != 1 || record_poll_state != 1) {
        state_unlock();
        return VITACOMPANION_RECORD_ERROR_INACTIVE;
    }
    recording_finish(&recorded, (uint64_t)ksceKernelGetSystemTimeWide());
    record_requested = 2;
    state_unlock();
    while (record_poll_state == 1)
        ksceKernelDelayThread(1000);
    state_lock();
    result = output ? ksceKernelCopyToUser(output,
        &recorded.output, sizeof(recorded.output)) : 0;
    record_requested = 0;
    state_unlock();
    return result;
}

int module_start(SceSize argc, const void *args)
{
    int result;

    (void)argc;
    (void)args;

    clear_state();
    state_mutex = ksceKernelCreateMutex(
        "vitacompanion_input_mutex", 0, 0, NULL);
    if (state_mutex < 0)
        return SCE_KERNEL_START_FAILED;
    ctrl_wake_flag = ksceKernelCreateEventFlag(
        "vitacompanion_input_wake", 0, 0, NULL);
    if (ctrl_wake_flag < 0)
        goto fail_mutex;

    result = install_touch_hooks();
    if (result < 0)
        goto fail_flag;
    result = vitacompanion_usb_init();
    if (result < 0)
        goto fail_hooks;

    ctrl_thread_id = ksceKernelCreateThread(
        "vitacompanion_input_thread", ctrl_thread,
        0x40, 0x2000, 0, 0, NULL);
    if (ctrl_thread_id < 0)
        goto fail_usb;

    ctrl_thread_running = 1;
    result = ksceKernelStartThread(ctrl_thread_id, 0, NULL);
    if (result < 0)
    {
        ctrl_thread_running = 0;
        ksceKernelDeleteThread(ctrl_thread_id);
        ctrl_thread_id = -1;
        goto fail_usb;
    }

    vitacompanion_button_init();
    return SCE_KERNEL_START_SUCCESS;

fail_usb:
    vitacompanion_usb_term();
fail_hooks:
    release_touch_hooks();
fail_flag:
    ksceKernelDeleteEventFlag(ctrl_wake_flag);
    ctrl_wake_flag = -1;
fail_mutex:
    ksceKernelDeleteMutex(state_mutex);
    state_mutex = -1;
    return SCE_KERNEL_START_FAILED;
}

int module_stop(SceSize argc, const void *args)
{
    (void)argc;
    (void)args;

    vitacompanion_recover_term();
    vitacompanion_module_term();
    vitacompanion_usb_term();

    state_lock();
    clear_state();
    state_unlock();

    ctrl_thread_running = 0;
    vitacompanion_input_wake();
    if (ctrl_thread_id >= 0)
    {
        ksceKernelWaitThreadEnd(ctrl_thread_id, NULL, NULL);
        ctrl_thread_id = -1;
    }
    vitacompanion_button_term();
    ksceKernelDeleteEventFlag(ctrl_wake_flag);
    ctrl_wake_flag = -1;

    release_touch_hooks();
    reset_ctrl_emulation();

    if (state_mutex >= 0)
    {
        ksceKernelDeleteMutex(state_mutex);
        state_mutex = -1;
    }

    return SCE_KERNEL_STOP_SUCCESS;
}

int _start(SceSize argc, const void *args)
    __attribute__((weak, alias("module_start")));
