#pragma once

int usb_start(void);
void usb_end(void);
/* Turned on at every boot. */
int usb_is_automatic(void);
void cmd_usb(char **arg_list, size_t arg_count, char *res_msg);
