/*
 * Connects to the Wi-Fi again when the system has given up.
 *
 * After a start, a wake-up or a lost connection, SceShell looks for the saved
 * access points three times in a row. If none answers in time it does nothing
 * more, until something needs the network. Only a DevKit tries again every
 * second. Ask for it in the same way as SceShell does there, for as long as there
 * is no connection. Nothing runs in standby.
 */
#include "wifi.h"

#include "config.h"
#include "log.h"

#include <psp2/net/net.h>
#include <psp2/net/netctl.h>
#include <psp2/power.h>
#include <stdint.h>
#include <string.h>
#include <taihen.h>

#define CONFIG_KEY "wifi"

#define NETCTL_LIBRARY_NID 0xC6083AE1u
#define NETCTL_IS_WLAN_ON_NID 0xC15740E9u
#define NETCTL_GET_ADHOC_STATE_NID 0x0961A561u
#define NET_INTERNAL_LIBRARY_NID 0x9E8A69FDu
#define NET_REQUEST_CONNECTION_NID 0x93F2FF08u
#define DO_NOT_WAIT 0x80

#define RETRY_SECONDS 10
#define MIN_BATTERY_PERCENT 20

static volatile bool reconnect = true;
static int waited;

static uintptr_t find(const char *module, uint32_t library, uint32_t function)
{
    uintptr_t address = 0;

    if (taiGetModuleExportFunc(module, library, function, &address) < 0)
        return 0;
    return address;
}

/* An error if there is no battery, or it is not known yet. */
static bool battery_is_low(void)
{
    int percent = scePowerGetBatteryLifePercent();

    return !scePowerIsPowerOnline() && percent >= 0 &&
        percent < MIN_BATTERY_PERCENT;
}

static void request_connection(void)
{
    int (*get_adhoc_state)(int *) = (int (*)(int *))find("SceLibNetCtl",
        NETCTL_LIBRARY_NID, NETCTL_GET_ADHOC_STATE_NID);
    int (*is_wlan_on)(int *) = (int (*)(int *))find("SceLibNetCtl",
        NETCTL_LIBRARY_NID, NETCTL_IS_WLAN_ON_NID);
    int (*request)(int, int) = (int (*)(int, int))find("SceNet",
        NET_INTERNAL_LIBRARY_NID, NET_REQUEST_CONNECTION_NID);
    int adhoc = SCE_NETCTL_STATE_DISCONNECTED;
    int on = 0;
    int net;
    int result;

    /* SceShell would ask the user to turn the Wi-Fi on, or to leave the ad hoc
     * mode of a game. */
    if (!request || !is_wlan_on || is_wlan_on(&on) < 0 || !on ||
        !get_adhoc_state || get_adhoc_state(&adhoc) < 0 ||
        adhoc != SCE_NETCTL_STATE_DISCONNECTED || battery_is_low())
        return;
    net = sceNetSocket("vitacompanion_wifi", SCE_NET_AF_INET,
        SCE_NET_SOCK_DGRAM, 0);
    if (net < 0)
        return;
    result = request(net, DO_NOT_WAIT);
    LOG("Wi-Fi connection requested: 0x%08X\n", result);
    (void)result;
    sceNetSocketClose(net);
}

void wifi_start(void)
{
    char saved[16];

    reconnect = config_get(CONFIG_KEY, saved, sizeof(saved)) < 0 ||
        strcmp(saved, "system");
    waited = 0;
}

void wifi_poll(int state)
{
    if (!reconnect || state != SCE_NETCTL_STATE_DISCONNECTED)
    {
        waited = 0;
        return;
    }
    if (++waited < RETRY_SECONDS)
        return;
    waited = 0;
    request_connection();
}

int wifi_set_reconnect(bool enable)
{
    reconnect = enable;
    return config_set(CONFIG_KEY, enable ? "reconnect" : "system");
}

bool wifi_reconnects(void)
{
    return reconnect;
}
