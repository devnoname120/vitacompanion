import unittest

from test_command_features import compile_and_run


class RecordingTests(unittest.TestCase):
    def test_buffered_samples_keep_spacing_and_merge_with_control_events(self):
        compile_and_run(
            r'''
            #include "recording.h"
            #include "record.h"
            #include "command_limits.h"
            #include <string.h>
            static recording_state state;
            static char text[CMD_RESPONSE_MAX];
            int main(void) {
                recording_clock clock = {5000000, 1100000};
                recording_contact contact = {1, 7, 20, 30};
                uint8_t sticks[] = {128, 128, 128, 128};
                recording_begin(&state, 1000000);
                recording_control(&state, 1090000, 0x4000, sticks);
                recording_touch(&state,
                    recording_sample_time(&clock, 4950000, 1100000), 0, &contact, 1);
                recording_touch(&state,
                    recording_sample_time(&clock, 5000000, 1100000), 0, 0, 0);
                recording_finish(&state, 1200000);
                if (record_format(&state.output, text, sizeof(text)) < 0 ||
                    strcmp(text, "release all; wait 50ms; press front-touch 0 20 30;"
                        " wait 40ms; press cross; wait 10ms; release front-touch 0;"
                        " wait 100ms; release all;\n"))
                    return 1;
                if (recording_sample_time(&clock, 9000000, 1100000) != 1100000 ||
                    recording_sample_time(&clock, 0, 1100000) != 0)
                    return 2;
                return 0;
            }
            ''',
            ("kernel/recording.c", "src/record_format.c"),
            include_dirs=("kernel",),
        )

    def test_changes_timing_touch_ids_and_complete_replay(self):
        compile_and_run(
            r'''
            #include "recording.h"
            #include "record.h"
            #include "parser.h"
            #include "command_limits.h"
            #include <string.h>

            static recording_state state;
            static char text[CMD_RESPONSE_MAX];

            int main(void) {
                uint8_t sticks[4] = {0, 255, 128, 128};
                recording_contact contacts[2] = {
                    {1, 7, 100, 200}, {1, 9, 300, 400}
                };
                recording_contact reordered[2] = {
                    {1, 9, 300, 400}, {1, 7, 100, 200}
                };
                char *commands[CMD_MAX];
                size_t count, i;
                uint32_t elapsed = 0;
                const char *expected =
                    "release all; wait 10ms; press cross; press left-stick 0 255;"
                    " wait 40ms; press front-touch 0 100 200; press front-touch 1 300 400;"
                    " wait 50ms; release front-touch 1; press front-touch 0 120 220;"
                    " wait 10ms; release cross; press left-stick 128 128;"
                    " wait 90ms; release front-touch 0; wait 100ms; release all;\n";

                recording_begin(&state, 1000000);
                recording_control(&state, 1010000, 0x4000, sticks);
                recording_touch(&state, 1050000, 0, contacts, 2);
                recording_touch(&state, 1075000, 0, reordered, 2);
                contacts[0].x = 120;
                contacts[0].y = 220;
                recording_touch(&state, 1100000, 0, contacts, 1);
                sticks[0] = sticks[1] = 128;
                recording_control(&state, 1110000, 0, sticks);
                recording_touch(&state, 1200000, 0, 0, 0);
                recording_finish(&state, 1300000);
                if (record_format(&state.output, text, sizeof(text)) < 0 ||
                    strcmp(text, expected))
                    return 1;
                if (!parse_cmd_chain(text, strlen(text), commands, CMD_MAX, &count))
                    return 2;
                for (i = 0; i < count; ++i) {
                    char *args[20];
                    size_t argc = parse_cmd(commands[i], strlen(commands[i]), args, 20);
                    vitacompanion_input_action action;
                    uint32_t delay;
                    if (!strcmp(args[0], "wait")) {
                        if (argc != 2 || !parse_wait_duration_ms(args[1], &delay))
                            return 3;
                        elapsed += delay;
                    } else if (!strcmp(args[0], "press")) {
                        if (vitacompanion_parse_press(args, argc, &action) < 0)
                            return 4;
                    } else if (!strcmp(args[0], "release")) {
                        if (vitacompanion_parse_release(args, argc, &action) < 0)
                            return 5;
                    } else return 6;
                }
                return elapsed == 300 ? 0 : 7;
            }
            ''',
            ("kernel/recording.c", "src/record_format.c", "src/parser.c", "src/input_parse.c"),
            include_dirs=("kernel",),
        )

    def test_large_recordings_fit_replay_limits_and_overflow_is_explicit(self):
        compile_and_run(
            r'''
            #include "recording.h"
            #include "record.h"
            #include "parser.h"
            #include "command_limits.h"
            #include <string.h>

            static recording_state state;
            static char text[CMD_RESPONSE_MAX];
            static char *commands[CMD_MAX];

            int main(void) {
                recording_contact contact = {1, 42, 0, 0};
                size_t count;
                unsigned int i;

                recording_begin(&state, 0);
                for (i = 0; i < VITACOMPANION_RECORD_MAX_EVENTS; ++i) {
                    contact.x = (uint16_t)(i & 1 ? 1919 : 0);
                    contact.y = (uint16_t)(i & 1 ? 1087 : 0);
                    recording_touch(&state, i * 1000, 1, &contact, 1);
                }
                recording_finish(&state, 2000000);
                if (state.output.count != VITACOMPANION_RECORD_MAX_EVENTS ||
                    state.output.error || record_format(&state.output, text, sizeof(text)) < 0 ||
                    strlen(text) <= 2048 ||
                    !parse_cmd_chain(text, strlen(text), commands, CMD_MAX, &count) ||
                    count <= 32)
                    return 1;
                recording_touch(&state, 3000000, 1, 0, 0);
                if (state.output.error != VITACOMPANION_RECORD_ERROR_FULL ||
                    record_format(&state.output, text, sizeof(text)) >= 0 || text[0])
                    return 2;
                recording_begin(&state, 0);
                recording_finish(&state, 100000);
                if (record_format(&state.output, text, 8) >= 0 || text[0])
                    return 3;
                if (record_format(&state.output, text, sizeof(text)) < 0 ||
                    strcmp(text, "release all; wait 100ms; release all;\n"))
                    return 4;
                recording_touch(&state, 100000, 0, &contact, 5);
                if (!state.output.error)
                    return 5;
                return 0;
            }
            ''',
            ("kernel/recording.c", "src/record_format.c", "src/parser.c"),
            include_dirs=("kernel",),
        )
