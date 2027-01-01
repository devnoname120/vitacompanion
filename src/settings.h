#pragma once

#include <stdbool.h>
#include <stddef.h>

/* `config`: everything that is kept in vitacompanion.cfg. */
void cmd_config(char **arg_list, size_t arg_count, char *res_msg);
/* To be called every second: changes what the page in the Settings app asks. */
void settings_poll(void);
