#pragma once

#include <stdbool.h>
#include <stddef.h>

/* `config`: everything that is kept in vitacompanion.cfg. */
void cmd_config(char **arg_list, size_t arg_count, char *res_msg);
