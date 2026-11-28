#ifndef OCI_CONNECT_H
#define OCI_CONNECT_H

#include <windows.h>

#define OCI_ERR_TIMEOUT 1
#define OCI_ERR_NETWORK 2
#define OCI_ERR_AUTH 3
#define OCI_ERR_OTHER 4

typedef struct {
    char service[256];
    char username[128];
    char password[128];
    char version[64];
    int major_version;
} DBConnection;

BOOL oci_test_connection(const char* service, const char* username, const char* password, char* version, int* major_version);
BOOL oci_test_connection_ex(const char* service, const char* username, const char* password, 
                           char* version, int* major_version, char* error_title, char* error_msg);
BOOL oci_get_table_list(const char* service, const char* username, const char* password, char*** tables, int* count);
void oci_analyze_error(const char* output, int timeout, char* error_title, char* error_msg);

#endif