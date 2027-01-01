#pragma once

/* Turns on what `config recover` saved, off by default. */
int recover_start(void);
void recover_end(void);
const char *recover_mode_name(void);
/* The restart that follows is not a crash: the count starts again from 0. */
void recover_expect_reboot(void);
