#pragma once

void cmd_handle(char* cmd, unsigned int cmd_size, char* res_msg);

int cmd_thread(unsigned int args, void* argp);
int cmd_start();
void cmd_end();
void cmd_handle(char* cmd, unsigned int cmd_size, char* res_msg);
