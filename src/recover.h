#pragma once

#include <stdbool.h>

/* `config restart_on_crash`, off by default. */
int recover_start(void);
void recover_end(void);
bool recover_is_enabled(void);
/* The restart that follows is not a crash: the count starts again from 0. */
void recover_expect_reboot(void);
