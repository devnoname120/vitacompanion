/* Talks to Syscon, the microcontroller that stays on while the console is off:
 * see docs/auto-power-on.md. Callers never choose a command, an address or a
 * value: what can be changed is fixed here. */
#include "syscon.h"

#include <psp2kern/kernel/syscon.h>
#include <stdint.h>
#include <string.h>
#include <vitacompanion_kernel.h>
#include <vitacompanion_syscon.h>

#define COMMAND_WAKE_FACTOR 0x0010
#define COMMAND_CLOCK 0x0011
#define COMMAND_WATCHDOG 0x0013
#define COMMAND_SET_ALARM 0x0082
#define COMMAND_POWER_STATUS 0x0800
#define COMMAND_COLD_RESET 0x0801
#define COMMAND_READ_SETTINGS 0x1380
#define COMMAND_WRITE_SETTINGS 0x1381
#define COMMAND_OPEN_SETTINGS 0x1382
#define COMMAND_CLOSE_SETTINGS 0x1383
#define COMMAND_COMMIT_SETTINGS 0x1384

/* A packet, either way: the command or the state (2 bytes), the length of the
 * rest, the data, then a checksum. A reply has its result before the data. */
#define PACKET_LENGTH 2
#define REQUEST_DATA 3
#define REPLY_DATA 4

static void fill(SceSysconPacket *packet, unsigned int command,
    const uint8_t *arguments, unsigned int argument_count)
{
    memset(packet, 0, sizeof(*packet));
    packet->tx[0] = (uint8_t)command;
    packet->tx[1] = (uint8_t)(command >> 8);
    packet->tx[PACKET_LENGTH] = (uint8_t)(argument_count + 1);
    if (argument_count)
        memcpy(&packet->tx[REQUEST_DATA], arguments, argument_count);
}

static int execute(unsigned int command, const uint8_t *arguments,
    unsigned int argument_count, void *data, unsigned int size)
{
    SceSysconPacket packet;
    unsigned int count;
    int result;

    fill(&packet, command, arguments, argument_count);

    result = ksceSysconCmdExec(&packet, 0);
    if (result < 0)
        return result;

    /* The length also counts the result and the checksum. */
    if (packet.rx[PACKET_LENGTH] < 2)
        return VITACOMPANION_SYSCON_ERROR_REPLY;
    count = packet.rx[PACKET_LENGTH] - 2;
    if (count > size || REPLY_DATA + count > sizeof(packet.rx))
        return VITACOMPANION_SYSCON_ERROR_REPLY;
    if (data && count)
        memcpy(data, &packet.rx[REPLY_DATA], count);
    return (int)count;
}

static int read_settings(unsigned int offset, void *data, unsigned int size)
{
    uint8_t arguments[3];
    int result;

    if (!size || offset >= VITACOMPANION_SYSCON_SETTINGS_SIZE ||
        size > VITACOMPANION_SYSCON_SETTINGS_SIZE - offset)
        return VITACOMPANION_SYSCON_ERROR_ARGUMENT;

    arguments[0] = (uint8_t)offset;
    arguments[1] = (uint8_t)(offset >> 8);
    arguments[2] = (uint8_t)size;
    result = execute(COMMAND_READ_SETTINGS, arguments, sizeof(arguments),
        data, size);
    if (result >= 0 && (unsigned int)result != size)
        return VITACOMPANION_SYSCON_ERROR_REPLY;
    return result;
}

static int copy_word(uint32_t value, void *data, unsigned int size)
{
    if (size < sizeof(value))
        return VITACOMPANION_SYSCON_ERROR_ARGUMENT;
    memcpy(data, &value, sizeof(value));
    return sizeof(value);
}

int vitacompanion_syscon_read(int item, unsigned int offset, void *data,
    unsigned int size)
{
    if (size > VITACOMPANION_SYSCON_MAX_READ)
        return VITACOMPANION_SYSCON_ERROR_ARGUMENT;

    switch (item)
    {
    case VITACOMPANION_SYSCON_SETTINGS:
        return read_settings(offset, data, size);
    case VITACOMPANION_SYSCON_BOARD:
        return copy_word((uint32_t)ksceSysconGetHardwareInfo(), data, size);
    case VITACOMPANION_SYSCON_VERSION:
        return copy_word((uint32_t)ksceSysconGetBaryonVersion(), data, size);
    case VITACOMPANION_SYSCON_WAKE_FACTOR:
        return execute(COMMAND_WAKE_FACTOR, NULL, 0, data, size);
    case VITACOMPANION_SYSCON_WATCHDOG:
        return execute(COMMAND_WATCHDOG, NULL, 0, data, size);
    case VITACOMPANION_SYSCON_POWER_STATUS:
        return execute(COMMAND_POWER_STATUS, NULL, 0, data, size);
    case VITACOMPANION_SYSCON_LOG:
        if (!size || offset > UINT16_MAX)
            return VITACOMPANION_SYSCON_ERROR_ARGUMENT;
        return ksceSysconLogReadData((unsigned short)offset, data, size);
    default:
        return VITACOMPANION_SYSCON_ERROR_ARGUMENT;
    }
}

/* Exactly size bytes of the settings, at most 4, as a little-endian number. */
static int read_value(unsigned int offset, unsigned int size, uint32_t *value)
{
    uint8_t data[4] = {0};
    int result = read_settings(offset, data, size);

    if (result < 0)
        return result;
    *value = data[0] | (uint32_t)data[1] << 8 | (uint32_t)data[2] << 16 |
        (uint32_t)data[3] << 24;
    return 0;
}

static int read_values(vitacompanion_syscon_values *values)
{
    int result = read_value(SYSCON_POWER_ON, 2, &values->power_on);

    if (result >= 0)
        result = read_value(SYSCON_WAKE_MASK_OFF, 4, &values->wake_mask_off);
    if (result >= 0)
        result = read_value(SYSCON_WAKE_MASK_SUSPEND, 4,
            &values->wake_mask_suspend);
    return result;
}

/* The checks of `syscon check`, for a console that may already have changes. */
static int check_layout(const vitacompanion_syscon_values *values)
{
    uint32_t stock = syscon_stock_wake_mask(
        (uint32_t)ksceSysconGetHardwareInfo());
    uint32_t voltage;
    uint32_t demo_mode;
    uint8_t watchdog[2];
    int result = read_value(SYSCON_BATTERY_VOLTAGE, 2, &voltage);

    if (result >= 0)
        result = read_value(SYSCON_DEMO_MODE, 2, &demo_mode);
    if (result < 0)
        return result;
    result = execute(COMMAND_WATCHDOG, NULL, 0, watchdog, sizeof(watchdog));
    if (result < 0)
        return result;
    if (!stock || result != sizeof(watchdog) ||
        (watchdog[0] | watchdog[1] << 8) != SYSCON_STOCK_WATCHDOG ||
        voltage != SYSCON_STOCK_BATTERY_VOLTAGE || demo_mode ||
        (values->power_on & ~(uint32_t)SYSCON_POWER_ON_BITS) ||
        (values->wake_mask_off & ~(uint32_t)SYSCON_WAKE_MASK_ALARM) != stock ||
        (values->wake_mask_suspend & ~(uint32_t)SYSCON_WAKE_MASK_ALARM) !=
            SYSCON_STOCK_WAKE_MASK_SUSPEND)
        return VITACOMPANION_SYSCON_ERROR_LAYOUT;
    return 0;
}

static uint32_t with_bit(uint32_t value, uint32_t bit, unsigned int change,
    unsigned int bits, unsigned int values)
{
    if (!(bits & change))
        return value;
    return values & change ? value | bit : value & ~bit;
}

static int same_values(const vitacompanion_syscon_values *a,
    const vitacompanion_syscon_values *b)
{
    return a->power_on == b->power_on &&
        a->wake_mask_off == b->wake_mask_off &&
        a->wake_mask_suspend == b->wake_mask_suspend;
}

/* The low bytes of a value, in the open copy of the settings. */
static int write_value(unsigned int offset, unsigned int size, uint32_t old,
    uint32_t value)
{
    uint8_t arguments[5];

    if (value == old)
        return 0;
    arguments[0] = (uint8_t)offset;
    arguments[1] = (uint8_t)(offset >> 8);
    arguments[2] = (uint8_t)size;
    arguments[3] = (uint8_t)value;
    arguments[4] = (uint8_t)(value >> 8);
    return execute(COMMAND_WRITE_SETTINGS, arguments, 3 + size, NULL, 0);
}

static int write_values(const vitacompanion_syscon_values *old,
    const vitacompanion_syscon_values *values)
{
    int closed;
    int result = execute(COMMAND_OPEN_SETTINGS, NULL, 0, NULL, 0);

    if (result < 0)
        return result;
    result = write_value(SYSCON_POWER_ON, 2, old->power_on, values->power_on);
    if (result >= 0)
        result = write_value(SYSCON_WAKE_MASK_OFF, 1, old->wake_mask_off,
            values->wake_mask_off);
    if (result >= 0)
        result = write_value(SYSCON_WAKE_MASK_SUSPEND, 1,
            old->wake_mask_suspend, values->wake_mask_suspend);
    /* One write to the flash for everything, and none after an error. */
    if (result >= 0)
        result = execute(COMMAND_COMMIT_SETTINGS, NULL, 0, NULL, 0);
    closed = execute(COMMAND_CLOSE_SETTINGS, NULL, 0, NULL, 0);
    return result < 0 ? result : closed;
}

static int change_settings(unsigned int bits, unsigned int values,
    vitacompanion_syscon_change *change)
{
    vitacompanion_syscon_values wanted;
    int written;
    int result = read_values(&change->before);

    if (result < 0)
        return result;
    change->after = change->before;
    result = check_layout(&change->before);
    if (result < 0)
        return result;

    wanted = change->before;
    wanted.power_on = with_bit(wanted.power_on, SYSCON_POWER_ON_CHARGER,
        VITACOMPANION_SYSCON_CHARGER, bits, values);
    wanted.power_on = with_bit(wanted.power_on, SYSCON_POWER_ON_CHARGE_HOLD,
        VITACOMPANION_SYSCON_CHARGE_HOLD, bits, values);
    wanted.wake_mask_off = with_bit(wanted.wake_mask_off,
        SYSCON_WAKE_MASK_ALARM, VITACOMPANION_SYSCON_ALARM_OFF, bits, values);
    wanted.wake_mask_suspend = with_bit(wanted.wake_mask_suspend,
        SYSCON_WAKE_MASK_ALARM, VITACOMPANION_SYSCON_ALARM_SUSPEND, bits,
        values);
    if (same_values(&wanted, &change->before))
        return 0;

    written = write_values(&change->before, &wanted);
    /* Also after an error, to say what is there now. */
    result = read_values(&change->after);
    if (written < 0)
        return written;
    if (result < 0)
        return result;
    return same_values(&wanted, &change->after) ?
        1 : VITACOMPANION_SYSCON_ERROR_VERIFY;
}

int vitacompanion_syscon_apply(unsigned int bits, unsigned int values,
    vitacompanion_syscon_change *change)
{
    static int entered;
    int result;

    memset(change, 0, sizeof(*change));
    if ((bits | values) & ~(unsigned int)VITACOMPANION_SYSCON_CHANGES)
        return VITACOMPANION_SYSCON_ERROR_ARGUMENT;
    if (__atomic_exchange_n(&entered, 1, __ATOMIC_ACQUIRE))
        return VITACOMPANION_SYSCON_ERROR_BUSY;
    result = change_settings(bits, values, change);
    __atomic_store_n(&entered, 0, __ATOMIC_RELEASE);
    return result;
}

int vitacompanion_syscon_set_alarm(uint32_t half_seconds, int mode)
{
    uint8_t data[5];
    uint32_t clock;
    int result = execute(COMMAND_CLOCK, NULL, 0, data, sizeof(clock));

    if (result < 0)
        return result;
    if (result != sizeof(clock))
        return VITACOMPANION_SYSCON_ERROR_REPLY;
    clock = data[0] | (uint32_t)data[1] << 8 | (uint32_t)data[2] << 16 |
        (uint32_t)data[3] << 24;
    /* Also if it is too far ahead to be a time. */
    if (half_seconds < VITACOMPANION_NO_ALARM - clock)
        clock += half_seconds;
    else
        clock = VITACOMPANION_NO_ALARM;
    data[0] = (uint8_t)clock;
    data[1] = (uint8_t)(clock >> 8);
    data[2] = (uint8_t)(clock >> 16);
    data[3] = (uint8_t)(clock >> 24);
    data[4] = (uint8_t)mode;
    return execute(COMMAND_SET_ALARM, data, sizeof(data), NULL, 0);
}

int vitacompanion_syscon_cold_reset(void)
{
    /* Used until the console restarts. */
    static SceSysconPacket packet;
    static int sent;

    if (__atomic_exchange_n(&sent, 1, __ATOMIC_ACQ_REL))
        return 0;
    fill(&packet, COMMAND_COLD_RESET, NULL, 0);
    return ksceSysconCmdExecAsync(&packet, 0, NULL, NULL);
}
