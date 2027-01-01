import unittest

from test_command_features import ROOT, compile_and_run


class SettingsTests(unittest.TestCase):
    def test_config(self):
        compile_and_run(
            r"""
            #include "settings.h"
            #include "cmd_definitions.h"
            #include "nosleep.h"
            #include "recover.h"
            #include "usb.h"
            #include "wifi.h"

            #include <stdio.h>
            #include <string.h>

            #define CHECK(condition) \
                do { \
                    if (!(condition)) { \
                        fprintf(stderr, "line %d: %s\n%s", __LINE__, \
                            #condition, out); \
                        return 1; \
                    } \
                } while (0)

            static char out[65536];
            static char last[64];
            static bool only_screen, charge_only_screen = true;
            static int automatic, save_result;
            static bool reconnects = true;

            bool wifi_reconnects(void) { return reconnects; }
            int wifi_set_reconnect(bool value)
            {
                reconnects = value;
                return save_result;
            }

            static void note(char **arguments, size_t count, char *reply)
            {
                snprintf(last, sizeof(last), "%s %s %d", arguments[0],
                    arguments[1], (int)count);
                strcpy(reply, "done\n");
            }
            void cmd_nosleep(char **a, size_t c, char *r) { note(a, c, r); }
            void cmd_recover(char **a, size_t c, char *r) { note(a, c, r); }
            void cmd_usb(char **a, size_t c, char *r) { note(a, c, r); }
            nosleep_mode nosleep_get_mode(void) { return NOSLEEP_BATTERY; }
            const char *nosleep_mode_name(nosleep_mode mode)
            { return mode == NOSLEEP_BATTERY ? "battery" : "?"; }
            bool recover_is_enabled(void) { return true; }
            int usb_is_automatic(void) { return automatic; }
            bool nosleep_button_only_screen(bool on_charge)
            {
                return on_charge ? charge_only_screen : only_screen;
            }
            int nosleep_set_button(bool on_charge, bool value)
            {
                if (on_charge)
                    charge_only_screen = value;
                else
                    only_screen = value;
                return save_result;
            }

            static void run(char *name, char *value)
            {
                char *arguments[] = {"config", name, value};

                memset(out, 'x', sizeof(out));
                last[0] = '\0';
                cmd_config(arguments, value ? 3 : name ? 2 : 1, out);
            }

            int main(void)
            {
                /* As in the file. */
                run(NULL, NULL);
                CHECK(!strcmp(out, "nosleep=battery\npower_button_on_battery=standby\n"
                    "power_button_on_charge=screen_off\n"
                    "restart_on_crash=on\nusb=manual\nwifi=reconnect\n"));
                automatic = 1;
                run(NULL, NULL);
                CHECK(strstr(out, "usb=auto\n"));

                run("nosleep", NULL);
                CHECK(!strcmp(last, "nosleep status 2"));
                run("nosleep", "never");
                CHECK(!strcmp(last, "nosleep never 2"));
                run("restart_on_crash", "off");
                CHECK(!strcmp(last, "restart_on_crash off 2"));

                /* The actions of `usb` are not settings. */
                run("usb", "manual");
                CHECK(!strcmp(last, "usb manual 2"));
                run("usb", "off");
                CHECK(!last[0] && strstr(out, "Error: value should be"));

                run("power_button_on_battery", "screen_off");
                CHECK(only_screen && !strcmp(out,
                    "On battery, the power button only turns off the screen.\n"));
                run("power_button_on_battery", NULL);
                CHECK(only_screen && !strstr(out, "Error"));
                run("power_button_on_battery", "off");
                CHECK(only_screen && strstr(out, "Error: value should be"));
                run("power_button_on_charge", "standby");
                CHECK(only_screen && !charge_only_screen && !strcmp(out,
                    "Plugged in, the power button puts the console in standby "
                    "mode.\n"));
                run("wifi", "system");
                CHECK(!reconnects && strstr(out, "The system alone"));
                run("wifi", "on");
                CHECK(!reconnects && strstr(out, "Error: value should be"));
                save_result = -1;
                run("power_button_on_battery", "standby");
                CHECK(!only_screen && strstr(out, "Error: could not save it"));

                run("volume", NULL);
                CHECK(strstr(out, "Error: setting should be"));
                return 0;
            }
            """,
            ("src/settings.c",),
        )

    def test_old_names(self):
        definitions = (ROOT / "src" / "cmd_definitions.c").read_text()

        self.assertIn('.name = "nosleep", .description = NULL', definitions)
        self.assertRegex(definitions, r'\.name = "panel", \.description = NULL.*'
                                      r'\.executor = &cmd_screen')
        self.assertNotIn('.name = "recover"', definitions)


if __name__ == "__main__":
    unittest.main()
