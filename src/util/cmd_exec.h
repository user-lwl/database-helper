#ifndef CMD_EXEC_H
#define CMD_EXEC_H

#include <windows.h>

BOOL execute_command(const char* cmd, char* output, int output_size);
BOOL execute_command_timeout(const char* cmd, char* output, int output_size, 
                             int timeout_ms, int* is_timeout);
BOOL execute_backup(const char* service, const char* username, const char* password, 
                    const char* output_path, const char* tables, int table_count, 
                    int oracle_version, char* log);
BOOL execute_restore(const char* service, const char* username, const char* password, 
                     const char* input_path, const char* tables, int table_count, 
                     int oracle_version, char* log);

#endif