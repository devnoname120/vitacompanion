import unittest

from test_command_features import compile_and_run


class RecordDispatchTests(unittest.TestCase):
    def test_maximum_recording_is_accepted_by_the_actual_command_dispatcher(self):
        compile_and_run(
            r'''
            #include "recording.h"
            #include "record.h"
            #include "cmd.h"
            #include "cmd_definitions.h"
            #include "command_limits.h"
            #include "parser.h"
            #include <string.h>

            static recording_state state;
            static char request[CMD_REQUEST_MAX + 1];
            static char response[CMD_RES_MAX];
            static unsigned int presses, releases;
            static uint32_t clock_ms;

            static bool valid(char **args, size_t count, char *message) {
                vitacompanion_input_action action;
                uint32_t delay;
                (void)message;
                if (!strcmp(args[0], "wait"))
                    return count == 2 && parse_wait_duration_ms(args[1], &delay);
                if (!strcmp(args[0], "press"))
                    return vitacompanion_parse_press(args, count, &action) == 0;
                return vitacompanion_parse_release(args, count, &action) == 0;
            }
            static void execute(char **args, size_t count, char *message) {
                uint32_t delay;
                (void)count;
                message[0] = 0;
                if (!strcmp(args[0], "wait")) {
                    if (parse_wait_duration_ms(args[1], &delay)) clock_ms += delay;
                } else if (!strcmp(args[0], "press")) ++presses;
                else ++releases;
            }
            const cmd_definition *cmd_get_definition(char *name) {
                static const cmd_definition definitions[] = {
                    {"press", "", 1, 4, valid, execute},
                    {"release", "", 1, 2, valid, execute},
                    {"wait", "", 1, 1, valid, execute}
                };
                unsigned int i;
                for (i = 0; i < 3; ++i)
                    if (!strcmp(definitions[i].name, name)) return &definitions[i];
                return 0;
            }
            int main(void) {
                recording_contact contact = {1, 42, 0, 0};
                unsigned int i;
                recording_begin(&state, 0);
                for (i = 0; i < VITACOMPANION_RECORD_MAX_EVENTS; ++i) {
                    contact.x = (uint16_t)(i & 1 ? 1919 : 0);
                    recording_touch(&state, i * 1000, 0, &contact, 1);
                }
                recording_finish(&state, 1200000);
                if (record_format(&state.output, request, sizeof(response)) < 0)
                    return 1;
                cmd_handle(request, (unsigned int)strlen(request), response);
                if (response[0] || presses != 1024 || releases != 2 || clock_ms != 1200)
                    return 2;
                strcpy(request, "press cross; wait invalid;");
                presses = 0;
                cmd_handle(request, (unsigned int)strlen(request), response);
                if (presses) return 3;  /* Whole-chain validation precedes execution. */
                return 0;
            }
            ''',
            ("kernel/recording.c", "src/record_format.c", "src/parser.c",
             "src/input_parse.c", "src/cmd_dispatch.c"),
            include_dirs=("kernel",),
        )
