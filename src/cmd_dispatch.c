#include "cmd.h"
#include "cmd_definitions.h"
#include "command_limits.h"
#include "parser.h"

#include <stdbool.h>
#include <stdlib.h>
#include <string.h>

/* The command name, up to four arguments, and one more so that too many
 * arguments are noticed. There can be CMD_MAX of these arrays. */
#define ARG_MAX 6

typedef struct {
    const cmd_definition* definition;
    char* args[ARG_MAX];
    size_t arg_count;
} parsed_command;

static void response_append(char* response, const char* addition)
{
    size_t used = strlen(response);
    size_t available;

    if (used >= CMD_RES_MAX - 1)
        return;

    available = CMD_RES_MAX - used - 1;
    strncat(response, addition, available);
}

void cmd_handle(char* cmd, unsigned int cmd_size, char* res_msg)
{
    char** command_strings = calloc(CMD_MAX, sizeof(*command_strings));
    parsed_command* commands = NULL;
    char* command_response = malloc(CMD_RESPONSE_MAX);
    size_t command_count = 0;
    size_t command_index;

    res_msg[0] = '\0';
    if (!command_strings || !command_response)
    {
        strcpy(res_msg, "Error: Not enough memory to process command.\n");
        goto cleanup;
    }
    if (!parse_cmd_chain(cmd, cmd_size, command_strings, CMD_MAX,
        &command_count))
    {
        strcpy(res_msg, "Error: Too many chained commands.\n");
        goto cleanup;
    }

    if (command_count == 0)
    {
        strcpy(res_msg, "Error: Empty command.\n");
        goto cleanup;
    }

    commands = calloc(command_count, sizeof(*commands));
    if (!commands)
    {
        strcpy(res_msg, "Error: Not enough memory to process command.\n");
        goto cleanup;
    }

    for (command_index = 0; command_index < command_count; ++command_index)
    {
        parsed_command* parsed = &commands[command_index];

        parsed->arg_count = parse_cmd(command_strings[command_index],
            strlen(command_strings[command_index]), parsed->args, ARG_MAX);
        if (parsed->arg_count == 0)
        {
            strcpy(res_msg, "Error: Empty command.\n");
            goto cleanup;
        }

        parsed->definition = cmd_get_definition(parsed->args[0]);
        if (parsed->definition == NULL)
        {
            strcpy(res_msg, "Error: Unknown command.\n");
            goto cleanup;
        }

        if (parsed->arg_count - 1 <
                parsed->definition->min_arg_count ||
            parsed->arg_count - 1 >
                parsed->definition->max_arg_count)
        {
            strcpy(res_msg, "Error: Incorrect number of arguments.\n");
            goto cleanup;
        }

        if (parsed->definition->validator &&
            !parsed->definition->validator(parsed->args,
                parsed->arg_count, res_msg))
            goto cleanup;
    }

    for (command_index = 0; command_index < command_count; ++command_index)
    {
        parsed_command* parsed = &commands[command_index];

        command_response[0] = '\0';
        parsed->definition->executor(
            parsed->args, parsed->arg_count, command_response);
        response_append(res_msg, command_response);
    }

cleanup:
    free(command_response);
    free(commands);
    free(command_strings);
}
