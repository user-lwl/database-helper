#ifndef OCI_QUERY_H
#define OCI_QUERY_H

#include <windows.h>

BOOL execute_sql_query(const char* service, const char* username, const char* password, 
                       const char* sql, char*** results, int* row_count, int* col_count);
void free_query_results(char*** results, int row_count);

#endif