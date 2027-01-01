import unittest

from test_command_features import ROOT, compile_and_run


SYSCON_HEADER = r"""
    #pragma once
    typedef struct SceSysconPacket {
        struct SceSysconPacket *next;
        unsigned int status;
        int semaId;
        unsigned int unk;
        unsigned char tx[32];
        unsigned char rx[32];
        unsigned int unk1[4];
        int (*callback)(struct SceSysconPacket *packet, void *argp);
        void *argp;
        unsigned int time;
        unsigned int unk2[5];
    } SceSysconPacket;
    typedef int (*SceSysconCmdExecAsyncCallback)(SceSysconPacket *packet,
        void *argp);
    int ksceSysconCmdExec(SceSysconPacket *packet, unsigned int flags);
    int ksceSysconCmdExecAsync(SceSysconPacket *packet, unsigned int flags,
        SceSysconCmdExecAsyncCallback callback, void *argp);
    int ksceSysconGetHardwareInfo(void);
    int ksceSysconGetBaryonVersion(void);
    int ksceSysconLogReadData(unsigned short offset, void *buffer,
        unsigned int size);
"""

USER_HEADERS = {"psp2/io/fcntl.h": r"""
    #pragma once
    int sceIoSync(const char *device, unsigned int flags);
"""}

USER_MAIN = r"""
    #include "cmd_definitions.h"

    #include <stdint.h>
    #include <stdio.h>
    #include <string.h>
    #include <vitacompanion_kernel.h>

    #define CHECK(condition) \
        do { \
            if (!(condition)) { \
                fprintf(stderr, "line %d: %s\n%s", __LINE__, #condition, out); \
                return 1; \
            } \
        } while (0)

    static char out[65536];
    static uint8_t settings[VITACOMPANION_SYSCON_SETTINGS_SIZE];
    static uint32_t board, power;
    static uint16_t factor, watchdog;
    static int abi = VITACOMPANION_KERNEL_ABI_VERSION;
    static int reads, fail_at = -1, log_result;

    int vitaCompanionKernelGetApiVersion(void) { return abi; }

    static int give(void *buffer, unsigned int size, uint32_t value,
        unsigned int count)
    {
        unsigned int i;

        if (size < count)
            return VITACOMPANION_SYSCON_ERROR_REPLY;
        for (i = 0; i < count; ++i)
            ((uint8_t *)buffer)[i] = (uint8_t)(value >> (8 * i));
        return (int)count;
    }

    int vitaCompanionKernelSysconRead(int item, unsigned int offset,
        void *buffer, unsigned int size)
    {
        ++reads;
        switch (item)
        {
        case VITACOMPANION_SYSCON_SETTINGS:
            if ((int)offset == fail_at)
                return (int)0x80250101;
            if (size > VITACOMPANION_SYSCON_MAX_READ ||
                offset + size > sizeof(settings))
                return VITACOMPANION_SYSCON_ERROR_ARGUMENT;
            memcpy(buffer, settings + offset, size);
            return (int)size;
        case VITACOMPANION_SYSCON_BOARD:
            return give(buffer, size, board, 4);
        case VITACOMPANION_SYSCON_VERSION:
            return give(buffer, size, 0x0100060D, 4);
        case VITACOMPANION_SYSCON_WAKE_FACTOR:
            return give(buffer, size, factor, 2);
        case VITACOMPANION_SYSCON_WATCHDOG:
            return give(buffer, size, watchdog, 2);
        case VITACOMPANION_SYSCON_POWER_STATUS:
            return give(buffer, size, power, board >> 20 == 8 ? 4 : 2);
        case VITACOMPANION_SYSCON_LOG:
            if (offset != 0x18)
                return VITACOMPANION_SYSCON_ERROR_ARGUMENT;
            return log_result < 0 ? log_result : give(buffer, size, 5, 1);
        }
        return VITACOMPANION_SYSCON_ERROR_ARGUMENT;
    }

    /* What the kernel module does, without its checks. */
    static int change_result, change_calls;
    static unsigned int last_bits, last_values;

    static void get_values(vitacompanion_syscon_values *values)
    {
        memset(values, 0, sizeof(*values));
        memcpy(&values->power_on, settings + 0x1AA, 2);
        memcpy(&values->wake_mask_off, settings + 0x118, 4);
        memcpy(&values->wake_mask_suspend, settings + 0x120, 4);
    }

    static void set_bit(unsigned int offset, uint8_t bit, unsigned int change,
        unsigned int bits, unsigned int values)
    {
        if (bits & change)
            settings[offset] = (uint8_t)((settings[offset] & ~bit) |
                (values & change ? bit : 0));
    }

    int vitaCompanionKernelSysconChange(unsigned int bits,
        unsigned int values, vitacompanion_syscon_change *change)
    {
        get_values(&change->before);
        if (bits)
        {
            ++change_calls;
            last_bits = bits;
            last_values = values;
        }
        if (change_result < 0)
        {
            change->after = change->before;
            return change_result;
        }
        set_bit(0x1AA, 1, VITACOMPANION_SYSCON_CHARGER, bits, values);
        set_bit(0x1AA, 8, VITACOMPANION_SYSCON_CHARGE_HOLD, bits, values);
        set_bit(0x118, 2, VITACOMPANION_SYSCON_ALARM_OFF, bits, values);
        set_bit(0x120, 2, VITACOMPANION_SYSCON_ALARM_SUSPEND, bits, values);
        get_values(&change->after);
        return memcmp(&change->before, &change->after,
            sizeof(change->before)) != 0;
    }

    static char saved[64];
    static int save_result, saves, lose_save;

    int sceIoSync(const char *device, unsigned int flags)
    {
        return strcmp(device, "ur0:") || flags ? -1 : 0;
    }

    int config_get(const char *key, char *value, size_t capacity)
    {
        if (strcmp(key, "syscon_backup") || !saved[0] ||
            strlen(saved) >= capacity)
            return -1;
        strcpy(value, saved);
        return 0;
    }

    int config_set(const char *key, const char *value)
    {
        if (strcmp(key, "syscon_backup"))
            return -1;
        ++saves;
        if (save_result >= 0 && !lose_save)
            strcpy(saved, value);
        return save_result;
    }

    static void reset(uint32_t console, uint32_t wake_mask)
    {
        memset(settings, 0, sizeof(settings));
        give(settings + 0xD6, 2, 0x0FA0, 2);
        give(settings + 0x118, 4, wake_mask, 4);
        give(settings + 0x120, 4, 0x001C0201, 4);
        board = console;
        factor = 0xFF14;
        watchdog = 0x0014;
        power = 0x40;
    }

    static void run(char *action)
    {
        char *arguments[] = {"syscon", action};

        memset(out, 'x', sizeof(out));
        cmd_syscon(arguments, 2, out);
    }

    static __attribute__((unused)) void run_with(char *action, char *first, char *second)
    {
        char *arguments[] = {"syscon", action, first, second};

        memset(out, 'x', sizeof(out));
        cmd_syscon(arguments, second ? 4 : 3, out);
    }
"""


class SysconTests(unittest.TestCase):
    def test_kernel_only_sends_read_commands(self):
        compile_and_run(
            r"""
            #include "syscon.h"

            #include <psp2kern/kernel/syscon.h>
            #include <stdint.h>
            #include <string.h>
            #include <vitacompanion_kernel.h>

            static unsigned int sent;
            static uint8_t last[32];
            static uint8_t reply[28];
            static int reply_count;
            static int exec_result;

            int ksceSysconCmdExecAsync(SceSysconPacket *packet,
                unsigned int flags, SceSysconCmdExecAsyncCallback callback,
                void *argp)
            {
                (void)packet; (void)flags; (void)callback; (void)argp;
                return -1;
            }

            int ksceSysconCmdExec(SceSysconPacket *packet, unsigned int flags)
            {
                if (flags)
                    return -1;
                ++sent;
                memcpy(last, packet->tx, sizeof(last));
                packet->rx[2] = (uint8_t)(reply_count + 2);
                memcpy(&packet->rx[4], reply, sizeof(reply));
                return exec_result;
            }
            int ksceSysconGetHardwareInfo(void) { return 0x00406000; }
            int ksceSysconGetBaryonVersion(void) { return 0x0100060D; }
            int ksceSysconLogReadData(unsigned short offset, void *buffer,
                unsigned int size)
            {
                if (offset != 0x18 || !size)
                    return -1;
                *(uint8_t *)buffer = 7;
                return 1;
            }

            int main(void)
            {
                static const unsigned int allowed[] = {
                    0x0010, 0x0013, 0x0800, 0x1380};
                uint8_t data[VITACOMPANION_SYSCON_MAX_READ];
                unsigned int i;
                int item;

                for (i = 0; i < sizeof(reply); ++i)
                    reply[i] = (uint8_t)(i + 1);

                /* The layout of docs/auto-power-on.md: AA 01 02. */
                reply_count = 2;
                if (vitacompanion_syscon_read(VITACOMPANION_SYSCON_SETTINGS,
                        0x1AA, data, 2) != 2 || memcmp(data, reply, 2) ||
                    memcmp(last, "\x80\x13\x04\xAA\x01\x02", 6))
                    return 1;

                reply_count = 24;
                if (vitacompanion_syscon_read(VITACOMPANION_SYSCON_SETTINGS,
                        0x3F0 - 24, data, 24) != 24 || memcmp(data, reply, 24))
                    return 2;

                /* Refused before anything is sent. */
                sent = 0;
                if (vitacompanion_syscon_read(VITACOMPANION_SYSCON_SETTINGS,
                        0x3F0 - 23, data, 24) >= 0 ||
                    vitacompanion_syscon_read(VITACOMPANION_SYSCON_SETTINGS,
                        0xFFFFFFFF, data, 2) >= 0 ||
                    vitacompanion_syscon_read(VITACOMPANION_SYSCON_SETTINGS,
                        0, data, 0) >= 0 ||
                    vitacompanion_syscon_read(VITACOMPANION_SYSCON_SETTINGS,
                        0, data, 25) >= 0 ||
                    vitacompanion_syscon_read(VITACOMPANION_SYSCON_BOARD,
                        0, data, 3) >= 0 ||
                    vitacompanion_syscon_read(VITACOMPANION_SYSCON_LOG,
                        0x10018, data, 4) >= 0 || sent)
                    return 3;

                /* A reply that does not fit, is short, or is an error. */
                reply_count = 4;
                if (vitacompanion_syscon_read(VITACOMPANION_SYSCON_WATCHDOG,
                        0, data, 2) != VITACOMPANION_SYSCON_ERROR_REPLY)
                    return 4;
                reply_count = 1;
                if (vitacompanion_syscon_read(VITACOMPANION_SYSCON_SETTINGS,
                        0, data, 2) != VITACOMPANION_SYSCON_ERROR_REPLY)
                    return 5;
                reply_count = -1;
                if (vitacompanion_syscon_read(VITACOMPANION_SYSCON_WATCHDOG,
                        0, data, 2) != VITACOMPANION_SYSCON_ERROR_REPLY)
                    return 6;
                reply_count = 2;
                exec_result = -5;
                if (vitacompanion_syscon_read(VITACOMPANION_SYSCON_WATCHDOG,
                        0, data, 2) != -5)
                    return 7;
                exec_result = 0;

                if (vitacompanion_syscon_read(VITACOMPANION_SYSCON_BOARD,
                        0, data, 4) != 4 || data[1] != 0x60 || data[2] != 0x40)
                    return 8;
                if (vitacompanion_syscon_read(VITACOMPANION_SYSCON_LOG,
                        0x18, data, 4) != 1 || data[0] != 7)
                    return 9;

                /* Whatever the caller asks for. */
                for (item = -300; item < 0x2000; ++item)
                {
                    unsigned int command;

                    sent = 0;
                    vitacompanion_syscon_read(item, 0, data, 2);
                    if (!sent)
                        continue;
                    command = last[0] | last[1] << 8;
                    for (i = 0; i < 4 && allowed[i] != command; ++i)
                        ;
                    if (i == 4)
                        return 10;
                }
                return 0;
            }
            """,
            ("kernel/syscon.c",),
            headers={"psp2kern/kernel/syscon.h": SYSCON_HEADER},
            include_dirs=("kernel",),
        )

    def test_check_report(self):
        compile_and_run(
            USER_MAIN + r"""
            int main(void)
            {
                reset(0x00406000, 0x07121E00);
                run("check");
                CHECK(!strcmp(out,
                    "Console: PCH-1000, board 0x00406000, Syscon 0x0100060D\n"
                    "OK    Battery default (0xD6): 0xFA0\n"
                    "OK    Wake mask, off (0x118): 0x7121E00\n"
                    "OK    Wake mask, suspend (0x120): 0x1C0201\n"
                    "OK    Demo mode (0x1A8): 0x0\n"
                    "OK    Power-on setting (0x1AA): 0x0\n"
                    "OK    Watchdog: 0x14\n"
                    "Last power-on: factor 0x14\n"
                    "Watchdog power-offs: 5\n"
                    "Power source: battery (status 0x40)\n"
                    "Result: everything is as expected.\n"));

                /* A slim has its own mask and a longer power status. */
                reset(0x00805038, 0x0B121E00);
                power = 0x004003C0;
                factor = 0xFF97;
                run("check");
                CHECK(strstr(out, "Console: PCH-2000"));
                CHECK(strstr(out, "Power source: charger (status 0x4003C0)\n"));
                CHECK(strstr(out, "factor 0x17, resumed\n"));
                CHECK(strstr(out, "Result: everything is as expected.\n"));

                power = 0x1C0;
                run("check");
                CHECK(strstr(out, "Power source: computer"));

                /* The mask of the other model. */
                reset(0x00406000, 0x0B121E00);
                run("check");
                CHECK(strstr(out,
                    "DIFF  Wake mask, off (0x118): 0xB121E00, expected 0x7121E00\n"));
                CHECK(strstr(out, "Result: STOP, 1 of 6 checks failed."));

                reset(0x00406000, 0x07121E00);
                settings[0x1AA] = 1;
                fail_at = 0xD6;
                run("check");
                CHECK(strstr(out,
                    "FAIL  Battery default (0xD6): cannot be read (0x80250101)\n"));
                CHECK(strstr(out,
                    "OK    Power-on setting (0x1AA): 0x1, with changes\n"));
                CHECK(strstr(out, "Result: STOP, 1 of 6 checks failed."));
                fail_at = -1;

                /* The counter is for information only. */
                reset(0x00406000, 0x07121E00);
                log_result = (int)0x80250101;
                run("check");
                CHECK(strstr(out, "Watchdog power-offs: cannot be read"));
                CHECK(strstr(out, "Result: everything is as expected.\n"));

                reset(0x00703030, 0x9B021E01);
                run("check");
                CHECK(strstr(out, "Console: PS TV"));
                CHECK(strstr(out, "Result: STOP, this model is not covered."));

                reads = 0;
                abi = VITACOMPANION_KERNEL_ABI_VERSION - 1;
                run("check");
                CHECK(reads == 0 && strstr(out, "Error: The kernel module"));
                return 0;
            }
            """,
            ("src/syscon.c",),
            headers=USER_HEADERS,
        )

    def test_dump_is_complete_or_an_error(self):
        compile_and_run(
            USER_MAIN + r"""
            int main(void)
            {
                char *bad[] = {"syscon", "write"};
                char *good[] = {"syscon", "dump"};
                const char *cursor = out;
                unsigned int offset, i;

                reset(0x00406000, 0x07121E00);
                for (i = 0; i < sizeof(settings); ++i)
                    settings[i] = (uint8_t)(i * 7 + (i >> 8));
                run("dump");
                for (offset = 0; offset < sizeof(settings); offset += 16)
                {
                    unsigned int value;

                    CHECK(sscanf(cursor, "%3X:", &value) == 1 && value == offset);
                    cursor += 4;
                    for (i = 0; i < 16; ++i, cursor += 3)
                        CHECK(sscanf(cursor, " %2X", &value) == 1 &&
                            value == settings[offset + i]);
                    CHECK(*cursor++ == '\n');
                }
                CHECK(*cursor == '\0');

                fail_at = 0x200;
                run("dump");
                CHECK(!strcmp(out,
                    "Error: Could not read the settings at 0x200 (0x80250101).\n"));

                CHECK(validate_syscon(good, 2, out));
                CHECK(!validate_syscon(bad, 2, out));
                return 0;
            }
            """,
            ("src/syscon.c",),
            headers=USER_HEADERS,
        )

    def test_kernel_writes_only_the_intended_bits_once(self):
        compile_and_run(
            r"""
            #include "syscon.h"

            #include <psp2kern/kernel/syscon.h>
            #include <stdint.h>
            #include <stdio.h>
            #include <string.h>
            #include <vitacompanion_kernel.h>

            #define CHECK(condition) \
                do { \
                    if (!(condition)) { \
                        fprintf(stderr, "line %d: %s\n", __LINE__, #condition); \
                        return 1; \
                    } \
                } while (0)

            /* A Syscon with two banks, like NGP/ernie/app/config.c. */
            static uint8_t bank[0x3F0], copy[0x3F0], stock[0x3F0];
            static int is_open, opens, writes, commits, closes, others;
            static int fail_command, lose_write, board, watchdog;
            static uint8_t sent[32], alarm[32];
            static unsigned int alarm_length;
            static uint32_t now = 0x01FFFFF0;
            static SceSysconPacket *reset_packet;

            static int answer(SceSysconPacket *packet, const void *data,
                unsigned int size)
            {
                packet->rx[2] = (uint8_t)(size + 2);
                if (size)
                    memcpy(&packet->rx[4], data, size);
                return 0;
            }

            int ksceSysconCmdExec(SceSysconPacket *packet, unsigned int flags)
            {
                int command = packet->tx[0] | packet->tx[1] << 8;
                unsigned int offset = packet->tx[3] | packet->tx[4] << 8;
                unsigned int size = packet->tx[5];
                uint8_t two[2];

                (void)flags;
                if (command == fail_command)
                    return (int)0x80250102;
                switch (command)
                {
                case 0x0011:
                    return answer(packet, &now, 4);
                case 0x0013:
                    two[0] = (uint8_t)watchdog;
                    two[1] = 0;
                    return answer(packet, two, 2);
                case 0x0082:
                    memcpy(alarm, &packet->tx[3], 8);
                    alarm_length = packet->tx[2];
                    return answer(packet, NULL, 0);
                case 0x1380:
                    return answer(packet, bank + offset, size);
                case 0x1381:
                    if (!is_open || packet->tx[2] != size + 4)
                        return -2;
                    ++writes;
                    memcpy(sent, packet->tx, sizeof(sent));
                    if (!lose_write)
                        memcpy(copy + offset, &packet->tx[6], size);
                    return answer(packet, NULL, 0);
                case 0x1382:
                    ++opens;
                    is_open = 1;
                    memcpy(copy, bank, sizeof(copy));
                    return answer(packet, NULL, 0);
                case 0x1383:
                    ++closes;
                    is_open = 0;
                    return answer(packet, NULL, 0);
                case 0x1384:
                    if (!is_open)
                        return -2;
                    ++commits;
                    memcpy(bank, copy, sizeof(bank));
                    return answer(packet, NULL, 0);
                }
                ++others;
                return -3;
            }
            int ksceSysconCmdExecAsync(SceSysconPacket *packet,
                unsigned int flags, SceSysconCmdExecAsyncCallback callback,
                void *argp)
            {
                if (flags || callback || argp || reset_packet)
                    return -1;
                reset_packet = packet;
                return 0;
            }
            int ksceSysconGetHardwareInfo(void) { return board; }
            int ksceSysconGetBaryonVersion(void) { return 0; }
            int ksceSysconLogReadData(unsigned short offset, void *buffer,
                unsigned int size)
            {
                (void)offset; (void)buffer; (void)size;
                return -1;
            }

            static void reset(void)
            {
                unsigned int i;

                for (i = 0; i < sizeof(bank); ++i)
                    bank[i] = (uint8_t)(i * 31 + 7);
                memcpy(bank + 0xD6, "\xA0\x0F", 2);
                memcpy(bank + 0x118, "\x00\x1E\x12\x0B", 4);
                memcpy(bank + 0x120, "\x01\x02\x1C\x00", 4);
                memset(bank + 0x1A8, 0, 4);
                memcpy(stock, bank, sizeof(bank));
                board = 0x00805038;
                watchdog = 0x14;
                opens = writes = commits = closes = fail_command = 0;
                lose_write = is_open = 0;
            }

            /* The settings that are not those of the last reset. */
            static int differences(void)
            {
                unsigned int i;
                int count = 0;

                for (i = 0; i < sizeof(bank); ++i)
                    count += bank[i] != stock[i];
                return count;
            }

            int main(void)
            {
                static const unsigned int layout[] = {
                    0xD6, 0xD7, 0x118, 0x119, 0x11A, 0x11B, 0x120, 0x121,
                    0x122, 0x123, 0x1A8, 0x1A9, 0x1AA, 0x1AB};
                static const int commands[] = {
                    0x1381, 0x1382, 0x1384, 0x1383, 0x1380, 0x0013};
                vitacompanion_syscon_change change;
                unsigned int i;

                /* Reading alone writes nothing. */
                reset();
                CHECK(vitacompanion_syscon_apply(0, 0, &change) == 0);
                CHECK(!opens && !differences());
                CHECK(change.before.wake_mask_off == 0x0B121E00 &&
                    change.before.wake_mask_suspend == 0x001C0201 &&
                    change.before.power_on == 0);

                /* The packet of docs/auto-power-on.md: AA 01 02 lo hi. */
                CHECK(vitacompanion_syscon_apply(1, 1, &change) == 1);
                CHECK(!memcmp(sent, "\x81\x13\x06\xAA\x01\x02\x01\x00", 8));
                CHECK(opens == 1 && writes == 1 && commits == 1 && closes == 1);
                CHECK(differences() == 1 && bank[0x1AA] == 1);
                CHECK(change.before.power_on == 0 && change.after.power_on == 1);

                /* Again: no write to the flash. */
                CHECK(vitacompanion_syscon_apply(1, 1, &change) == 0);
                CHECK(commits == 1 && change.before.power_on == 1);

                /* Only what was asked for, and one commit for all of it. */
                CHECK(vitacompanion_syscon_apply(14, 14, &change) == 1);
                CHECK(commits == 2 && writes == 4 && differences() == 3);
                CHECK(bank[0x1AA] == 9 && bank[0x118] == 2 && bank[0x120] == 3);
                CHECK(vitacompanion_syscon_apply(2, 0, &change) == 1);
                CHECK(bank[0x1AA] == 1 && bank[0x118] == 2);
                CHECK(vitacompanion_syscon_apply(15, 0, &change) == 1);
                CHECK(differences() == 0);

                /* Anything else in the layout: refused before the open. */
                for (i = 0; i < sizeof(layout) / sizeof(layout[0]); ++i)
                {
                    reset();
                    bank[layout[i]] ^= 0x10;
                    CHECK(vitacompanion_syscon_apply(15, 15, &change) ==
                        VITACOMPANION_SYSCON_ERROR_LAYOUT);
                    CHECK(!opens && !writes && !commits);
                }
                reset();
                board = 0x00406000; /* the other model's mask */
                CHECK(vitacompanion_syscon_apply(1, 1, &change) ==
                    VITACOMPANION_SYSCON_ERROR_LAYOUT && !opens);
                reset();
                board = 0x00703030; /* PS TV */
                CHECK(vitacompanion_syscon_apply(1, 1, &change) ==
                    VITACOMPANION_SYSCON_ERROR_LAYOUT && !opens);
                reset();
                watchdog = 0;
                CHECK(vitacompanion_syscon_apply(1, 1, &change) ==
                    VITACOMPANION_SYSCON_ERROR_LAYOUT && !opens);

                /* Not one of the four changes. */
                reset();
                CHECK(vitacompanion_syscon_apply(16, 0, &change) ==
                    VITACOMPANION_SYSCON_ERROR_ARGUMENT);
                CHECK(vitacompanion_syscon_apply(1, 17, &change) ==
                    VITACOMPANION_SYSCON_ERROR_ARGUMENT && !opens);

                /* After an error: no commit, and always closed. */
                for (i = 0; i < sizeof(commands) / sizeof(commands[0]); ++i)
                {
                    reset();
                    fail_command = commands[i];
                    CHECK(vitacompanion_syscon_apply(15, 15, &change) ==
                        (int)0x80250102);
                    CHECK(commits == (commands[i] == 0x1383));
                    CHECK(closes == (commands[i] == 0x1381 ||
                        commands[i] == 0x1384));
                }
                reset();
                lose_write = 1;
                CHECK(vitacompanion_syscon_apply(1, 1, &change) ==
                    VITACOMPANION_SYSCON_ERROR_VERIFY);
                CHECK(others == 0);

                /* 30 s ahead, kept when the power is cut. */
                CHECK(vitacompanion_syscon_set_alarm(60, 0) == 0);
                CHECK(alarm_length == 6 &&
                    !memcmp(alarm, "\x2C\x00\x00\x02\x00", 5));
                CHECK(vitacompanion_syscon_set_alarm(
                    VITACOMPANION_NO_ALARM, 1) == 0);
                CHECK(!memcmp(alarm, "\xFF\xFF\xFF\xFF\x01", 5));
                CHECK(vitacompanion_syscon_set_alarm(0xFE000020, 0) == 0);
                CHECK(!memcmp(alarm, "\xFF\xFF\xFF\xFF\x00", 5));

                CHECK(vitacompanion_syscon_cold_reset() == 0);
                CHECK(reset_packet &&
                    !memcmp(reset_packet->tx, "\x01\x08\x01", 3));
                CHECK(vitacompanion_syscon_cold_reset() == 0);
                return 0;
            }
            """,
            ("kernel/syscon.c",),
            headers={"psp2kern/kernel/syscon.h": SYSCON_HEADER},
            include_dirs=("kernel",),
        )

    def test_changes_are_backed_up_and_restored(self):
        compile_and_run(
            USER_MAIN + r"""
            int main(void)
            {
                char *none[] = {"syscon", "enable"};
                char *unknown[] = {"syscon", "enable", "charger", "all"};
                char *extra[] = {"syscon", "restore", "charger"};
                char *good[] = {"syscon", "disable", "charger", "alarm"};

                CHECK(!validate_syscon(none, 2, out));
                CHECK(!validate_syscon(unknown, 4, out));
                CHECK(!validate_syscon(extra, 3, out));
                CHECK(validate_syscon(good, 4, out));

                /* Without a backup there is no write and no restore. */
                reset(0x00805038, 0x0B121E00);
                save_result = -1;
                run_with("enable", "charger", NULL);
                CHECK(!change_calls && strstr(out, "Nothing was changed."));
                save_result = 0;
                lose_save = 1;
                run_with("enable", "charger", NULL);
                CHECK(!change_calls && strstr(out, "Nothing was changed."));
                lose_save = 0;
                run("restore");
                CHECK(!change_calls && strstr(out, "No old values were saved"));

                run_with("enable", "charger", NULL);
                CHECK(!strcmp(saved, "0000 0B121E00 001C0201"));
                CHECK(last_bits == 1 && last_values == 1);
                CHECK(!strcmp(out, "Changed.\n"
                    "Before: 0x1AA=0x0000 0x118=0x0B121E00 0x120=0x001C0201\n"
                    "Now: 0x1AA=0x0001 0x118=0x0B121E00 0x120=0x001C0201\n"));

                /* The oldest values are the ones that are kept. */
                saves = 0;
                run_with("enable", "alarm", "chargehold");
                CHECK(last_bits == 14 && last_values == 14 && !saves);
                run("show");
                CHECK(strstr(out, "charger: on (") &&
                    strstr(out, "chargehold: on (") &&
                    strstr(out, "alarm: on (") &&
                    strstr(out, "Before the first change: 0x1AA=0x0000 "));
                run("check");
                CHECK(strstr(out, "0x118): 0xB121E02, with changes\n") &&
                    strstr(out, "Result: everything is as expected.\n"));
                run_with("disable", "chargehold", NULL);
                CHECK(last_bits == 2 && last_values == 0);
                run("restore");
                CHECK(last_bits == 15 && last_values == 0 &&
                    strstr(out, "Changed.\n") && settings[0x1AA] == 0 &&
                    settings[0x118] == 0 && settings[0x120] == 1);
                run_with("disable", "charger", NULL);
                CHECK(strstr(out, "Nothing to change.\n"));

                /* A file from another model is replaced, never restored. */
                strcpy(saved, "0001 07121E00 001C0201");
                change_calls = 0;
                run("restore");
                CHECK(!change_calls && strstr(out, "Error:"));
                run_with("enable", "charger", NULL);
                CHECK(!strcmp(saved, "0000 0B121E00 001C0201"));

                change_result = VITACOMPANION_SYSCON_ERROR_LAYOUT;
                change_calls = saves = 0;
                run_with("enable", "charger", NULL);
                CHECK(!change_calls && !saves &&
                    strstr(out, "run `syscon check`"));
                return 0;
            }
            """,
            ("src/syscon.c",),
            headers=USER_HEADERS,
        )

    def test_syscall_is_exported_and_built(self):
        exports = (ROOT / "kernel" / "vitacompanion_kernel.yml").read_text()
        cmake = (ROOT / "CMakeLists.txt").read_text()

        self.assertIn("vitaCompanionKernelSysconRead", exports)
        self.assertIn("vitaCompanionKernelSysconChange", exports)
        self.assertIn("kernel/syscon.c", cmake)
        self.assertIn("src/syscon.c", cmake)


if __name__ == "__main__":
    unittest.main()
