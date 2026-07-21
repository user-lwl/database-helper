#include "cmd_exec.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>

BOOL execute_command(const char* cmd, char* output, int output_size) {
    int timeout = 0;
    return execute_command_timeout(cmd, output, output_size, INFINITE, &timeout);
}

BOOL execute_command_timeout(const char* cmd, char* output, int output_size, 
                             int timeout_ms, int* is_timeout) {
    SECURITY_ATTRIBUTES sa;
    HANDLE hRead, hWrite;
    
    *is_timeout = 0;
    output[0] = '\0';
    
    sa.nLength = sizeof(SECURITY_ATTRIBUTES);
    sa.lpSecurityDescriptor = NULL;
    sa.bInheritHandle = TRUE;
    
    if (!CreatePipe(&hRead, &hWrite, &sa, 0)) return FALSE;
    
    STARTUPINFO si;
    PROCESS_INFORMATION pi;
    
    ZeroMemory(&si, sizeof(STARTUPINFO));
    si.cb = sizeof(STARTUPINFO);
    si.hStdError = hWrite;
    si.hStdOutput = hWrite;
    si.dwFlags |= STARTF_USESTDHANDLES;
    
    char cmdline[2048];
    sprintf(cmdline, "cmd /c %s", cmd);
    
    if (!CreateProcess(NULL, cmdline, NULL, NULL, TRUE, 0, NULL, NULL, &si, &pi)) {
        CloseHandle(hRead);
        CloseHandle(hWrite);
        return FALSE;
    }
    
    CloseHandle(hWrite);
    
    DWORD bytes_read;
    int total_read = 0;
    char buffer[4096];
    
    DWORD start = GetTickCount();
    
    while (1) {
        DWORD available = 0;
        if (PeekNamedPipe(hRead, NULL, 0, NULL, &available, NULL) && available > 0) {
            if (ReadFile(hRead, buffer, sizeof(buffer)-1, &bytes_read, NULL) && bytes_read > 0) {
                buffer[bytes_read] = '\0';
                if (total_read + bytes_read < output_size - 1) {
                    strcat(output, buffer);
                    total_read += bytes_read;
                }
            }
        } else {
            if (WaitForSingleObject(pi.hProcess, 500) == WAIT_OBJECT_0) {
                if (PeekNamedPipe(hRead, NULL, 0, NULL, &available, NULL) && available > 0) {
                    if (ReadFile(hRead, buffer, sizeof(buffer)-1, &bytes_read, NULL) && bytes_read > 0) {
                        buffer[bytes_read] = '\0';
                        if (total_read + bytes_read < output_size - 1) {
                            strcat(output, buffer);
                            total_read += bytes_read;
                        }
                    }
                }
                break;
            }
            
            if (timeout_ms != INFINITE) {
                DWORD elapsed = GetTickCount() - start;
                if (elapsed >= (DWORD)timeout_ms) {
                    *is_timeout = 1;
                    TerminateProcess(pi.hProcess, 1);
                    CloseHandle(hRead);
                    CloseHandle(pi.hProcess);
                    CloseHandle(pi.hThread);
                    strcat(output, "\nERROR: Command execution timeout\n");
                    return FALSE;
                }
            }
        }
    }
    
    CloseHandle(hRead);
    CloseHandle(pi.hProcess);
    CloseHandle(pi.hThread);
    
    return total_read > 0;
}

BOOL execute_backup(const char* service, const char* username, const char* password, 
                    const char* output_path, const char* tables, int table_count, 
                    int oracle_version, char* log) {
    char cmd[4096];
    char log_path[1024];
    char* ext = strrchr(output_path, '.');
    
    if (ext && strcmp(ext, ".dmp") == 0) {
        strncpy(log_path, output_path, ext - output_path);
        log_path[ext - output_path] = '\0';
    } else {
        strcpy(log_path, output_path);
    }
    strcat(log_path, ".log");
    
    if (oracle_version >= 11) {
        if (table_count > 0 && tables && strlen(tables) > 0) {
            sprintf(cmd, "expdp %s/%s@%s dumpfile=%s logfile=%s tables=%s", 
                    username, password, service, output_path, log_path, tables);
        } else {
            sprintf(cmd, "expdp %s/%s@%s dumpfile=%s logfile=%s full=y", 
                    username, password, service, output_path, log_path);
        }
    } else {
        if (table_count > 0 && tables && strlen(tables) > 0) {
            sprintf(cmd, "exp %s/%s@%s file=%s log=%s tables=(%s)", 
                    username, password, service, output_path, log_path, tables);
        } else {
            sprintf(cmd, "exp %s/%s@%s file=%s log=%s full=y", 
                    username, password, service, output_path, log_path);
        }
    }
    
    strcpy(log, "");
    return execute_command(cmd, log, 8192);
}

BOOL execute_restore(const char* service, const char* username, const char* password, 
                     const char* input_path, const char* tables, int table_count, 
                     int oracle_version, char* log) {
    char cmd[4096];
    char log_path[1024];
    char* ext = strrchr(input_path, '.');
    
    if (ext && strcmp(ext, ".dmp") == 0) {
        strncpy(log_path, input_path, ext - input_path);
        log_path[ext - input_path] = '\0';
    } else {
        strcpy(log_path, input_path);
    }
    strcat(log_path, "_restore.log");
    
    if (oracle_version >= 11) {
        if (table_count > 0 && tables && strlen(tables) > 0) {
            sprintf(cmd, "impdp %s/%s@%s dumpfile=%s logfile=%s tables=%s", 
                    username, password, service, input_path, log_path, tables);
        } else {
            sprintf(cmd, "impdp %s/%s@%s dumpfile=%s logfile=%s full=y", 
                    username, password, service, input_path, log_path);
        }
    } else {
        if (table_count > 0 && tables && strlen(tables) > 0) {
            sprintf(cmd, "imp %s/%s@%s file=%s log=%s tables=(%s)", 
                    username, password, service, input_path, log_path, tables);
        } else {
            sprintf(cmd, "imp %s/%s@%s file=%s log=%s full=y", 
                    username, password, service, input_path, log_path);
        }
    }
    
    strcpy(log, "");
    return execute_command(cmd, log, 8192);
}