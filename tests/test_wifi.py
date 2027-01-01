import unittest

from test_command_features import compile_and_run


HEADERS = {
    "psp2/net/net.h": """
        #pragma once
        #define SCE_NET_AF_INET 2
        #define SCE_NET_SOCK_DGRAM 2
        int sceNetSocket(const char *name, int domain, int type, int protocol);
        int sceNetSocketClose(int id);
    """,
    "psp2/net/netctl.h": """
        #pragma once
        #define SCE_NETCTL_STATE_DISCONNECTED 0
        #define SCE_NETCTL_STATE_CONNECTED 3
    """,
    "psp2/power.h": """
        #pragma once
        int scePowerIsPowerOnline(void);
        int scePowerGetBatteryLifePercent(void);
    """,
    "taihen.h": """
        #pragma once
        #include <stdint.h>
        int taiGetModuleExportFunc(const char *module, uint32_t library,
            uint32_t function, uintptr_t *address);
    """,
}


class WifiTests(unittest.TestCase):
    def test_reconnects_for_as_long_as_it_takes(self):
        compile_and_run(
            r"""
            #include "wifi.h"

            #include <psp2/net/net.h>
            #include <psp2/power.h>
            #include <stddef.h>
            #include <stdio.h>
            #include <string.h>
            #include <taihen.h>

            #define CHECK(condition) \
                do { \
                    if (!(condition)) { \
                        fprintf(stderr, "line %d: %s\n", __LINE__, #condition); \
                        return 1; \
                    } \
                } while (0)

            static int requests, sockets, wlan_on = 1, found = 1;
            static int adhoc, online, percent = 80;
            static const char *saved;
            static char written[32];

            int scePowerIsPowerOnline(void) { return online; }
            int scePowerGetBatteryLifePercent(void) { return percent; }
            int sceNetSocket(const char *name, int domain, int type, int protocol)
            {
                (void)name; (void)domain; (void)type; (void)protocol;
                ++sockets;
                return 7;
            }
            int sceNetSocketClose(int id) { --sockets; return id == 7 ? 0 : -1; }
            static int is_on(int *value) { *value = wlan_on; return 0; }
            static int get_adhoc(int *value) { *value = adhoc; return 0; }
            static int request(int id, int flags)
            {
                requests += id == 7 && flags == 0x80;
                return 0;
            }
            int taiGetModuleExportFunc(const char *module, uint32_t library,
                uint32_t function, uintptr_t *address)
            {
                if (!found)
                    return -1;
                if (!strcmp(module, "SceLibNetCtl") &&
                    library == 0xC6083AE1 && function == 0xC15740E9)
                    *address = (uintptr_t)is_on;
                else if (!strcmp(module, "SceLibNetCtl") &&
                    library == 0xC6083AE1 && function == 0x0961A561)
                    *address = (uintptr_t)get_adhoc;
                else if (!strcmp(module, "SceNet") &&
                    library == 0x9E8A69FD && function == 0x93F2FF08)
                    *address = (uintptr_t)request;
                else
                    return -1;
                return 0;
            }
            int config_get(const char *key, char *value, size_t capacity)
            {
                if (!saved || strcmp(key, "wifi") || strlen(saved) >= capacity)
                    return -1;
                strcpy(value, saved);
                return 0;
            }
            int config_set(const char *key, const char *value)
            {
                snprintf(written, sizeof(written), "%s=%s", key, value);
                return 0;
            }

            /* The seconds until the next request, or 0. */
            static int next(int state, int limit)
            {
                int before = requests;
                int i;

                for (i = 1; i <= limit; ++i)
                {
                    wifi_poll(state);
                    if (requests != before)
                        return i;
                }
                return 0;
            }

            int main(void)
            {
                int i;

                wifi_start();
                CHECK(wifi_reconnects());
                /* Not known, connecting, connected. */
                CHECK(!next(-1, 400) && !next(1, 400) && !next(3, 400));
                /* A day. */
                for (i = 0; i < 8640; ++i)
                    CHECK(next(0, 1000) == 10);
                CHECK(!sockets);
                /* An attempt that is going on is left alone. */
                CHECK(!next(0, 9) && !next(2, 30) && next(0, 1000) == 10);

                /* SceShell would ask the user about these two. */
                wlan_on = 0;
                CHECK(!next(0, 1000));
                wlan_on = 1;
                adhoc = 3;
                CHECK(!next(0, 1000));
                adhoc = 0;
                found = 0;
                CHECK(!next(0, 1000));
                found = 1;

                percent = 19;
                CHECK(!next(0, 1000) && !sockets);
                online = 1;
                CHECK(next(0, 1000) == 10);
                online = 0;
                percent = 20;
                CHECK(next(0, 1000) == 10);
                percent = (int)0x802B0100; /* not known yet */
                CHECK(next(0, 1000) == 10);

                CHECK(wifi_set_reconnect(false) == 0);
                CHECK(!strcmp(written, "wifi=system") && !wifi_reconnects());
                CHECK(!next(0, 1000));
                saved = "system";
                wifi_start();
                CHECK(!wifi_reconnects() && !next(0, 1000));
                saved = "reconnect";
                wifi_start();
                CHECK(next(0, 1000) == 10);
                return 0;
            }
            """,
            ("src/wifi.c",),
            headers=HEADERS,
        )


if __name__ == "__main__":
    unittest.main()
