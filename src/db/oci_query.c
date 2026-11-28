#include "oci_query.h"
#include "../util/cmd_exec.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>

BOOL execute_sql_query(const char* service, const char* username, const char* password, 
                       const char* sql, char*** results, int* row_count, int* col_count) {
    char output[8192];
    char cmd[1024];
    
    sprintf(cmd, "sqlplus -S %s/%s@%s @%s", 
            username, password, service, "temp_query.sql");
    
    char temp_sql[1024];
    sprintf(temp_sql, "%s\\temp_query.sql", getenv("TEMP"));
    
    FILE* f = fopen(temp_sql, "w");
    if (!f) return FALSE;
    fprintf(f, "%s\nEXIT;\n", sql);
    fclose(f);
    
    if (!execute_command(cmd, output, sizeof(output))) {
        remove(temp_sql);
        return FALSE;
    }
    
    char* lines[256];
    int line_count = 0;
    char* token = strtok(output, "\n");
    
    while (token && line_count < 256) {
        size_t len = strlen(token);
        while (len > 0 && (token[len-1] == '\r' || token[len-1] == ' ')) {
            token[len-1] = '\0';
            len--;
        }
        if (len > 0 && strstr(token, "----------") == NULL) {
            lines[line_count] = malloc(len + 1);
            strcpy(lines[line_count], token);
            line_count++;
        }
        token = strtok(NULL, "\n");
    }
    
    *row_count = line_count;
    *col_count = 1;
    *results = malloc(line_count * sizeof(char*));
    for (int i = 0; i < line_count; i++) {
        (*results)[i] = lines[i];
    }
    
    remove(temp_sql);
    return TRUE;
}

void free_query_results(char*** results, int row_count) {
    if (*results) {
        for (int i = 0; i < row_count; i++) {
            free((*results)[i]);
        }
        free(*results);
        *results = NULL;
    }
}