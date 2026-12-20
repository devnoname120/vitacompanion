#pragma once

int usb_start(void);
void usb_end(void);
void cmd_usb(char **arg_list, size_t arg_count, char *res_msg);
