#include "oci_connect.h"
#include "../util/cmd_exec.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
#include <process.h>

static int parse_version(const char* version_str, int* major_version) {
    if (strstr(version_str, "10g")) { *major_version = 10; return 1; }
    if (strstr(version_str, "11g")) { *major_version = 11; return 1; }
    if (strstr(version_str, "12c")) { *major_version = 12; return 1; }
    if (strstr(version_str, "18c")) { *major_version = 18; return 1; }
    if (strstr(version_str, "19c")) { *major_version = 19; return 1; }
    if (strstr(version_str, "21c")) { *major_version = 21; return 1; }
    
    int ver;
    if (sscanf(version_str, "Oracle Database %d", &ver) == 1 && ver >= 10) {
        *major_version = ver;
        return 1;
    }
    return 0;
}

void oci_analyze_error(const char* output, int timeout, char* error_title, char* error_msg) {
    if (timeout) {
        strcpy(error_title, "连接超时");
        strcpy(error_msg, "连接数据库超时，可能的原因：\n"
            "1. 网络不通或防火墙阻止连接\n"
            "2. 数据库服务未启动\n"
            "3. 服务名配置错误\n"
            "4. 数据库服务器无响应\n\n"
            "建议检查：\n"
            "- ping数据库服务器IP\n"
            "- 检查监听是否启动(lsnrctl status)\n"
            "- 检查tnsnames.ora配置");
        return;
    }
    
    struct {
        const char* pattern;
        const char* title;
        const char* solution;
    } error_patterns[] = {
        {"ORA-12154", "TNS:无法解析指定的连接标识符", 
         "服务名解析失败，可能的原因：\n"
         "1. 服务名输入错误\n"
         "2. tnsnames.ora中没有配置该服务名\n"
         "3. ORACLE_HOME环境变量未正确配置\n"
         "4. sqlnet.ora配置问题"},
        {"ORA-12541", "TNS:无监听程序", 
         "监听程序未启动，可能的原因：\n"
         "1. 数据库服务器上的监听未启动\n"
         "2. 监听端口被防火墙阻止\n"
         "3. 服务器IP或端口配置错误\n"
         "建议：在服务器上执行 lsnrctl status 检查监听状态"},
        {"ORA-12543", "TNS:无法连接目的地", 
         "无法连接到目标数据库，可能的原因：\n"
         "1. 数据库服务器IP地址错误\n"
         "2. 网络不通或防火墙阻止\n"
         "3. 数据库实例未启动"},
        {"ORA-01017", "用户名或密码错误", 
         "用户名或密码错误，可能的原因：\n"
         "1. 用户名输入错误\n"
         "2. 密码输入错误\n"
         "3. 密码大小写敏感\n"
         "4. 用户被锁定"},
        {"ORA-28000", "账户已被锁定", 
         "账户已被锁定，可能的原因：\n"
         "1. 多次登录失败导致账户锁定\n"
         "2. 管理员手动锁定账户\n"
         "建议：联系DBA解锁账户"},
        {"ORA-28001", "密码已过期", 
         "密码已过期，可能的原因：\n"
         "1. 密码超过有效期\n"
         "建议：修改密码或联系DBA"},
        {"ORA-01034", "ORACLE不可用", 
         "数据库实例未启动，可能的原因：\n"
         "1. 数据库实例未启动\n"
         "2. 数据库正在启动或关闭中\n"
         "建议：在服务器上检查数据库状态"},
        {"ORA-12500", "无法启动专用服务器进程", 
         "无法启动服务器进程，可能的原因：\n"
         "1. 数据库实例未启动\n"
         "2. 服务器内存不足\n"
         "3. 数据库参数配置问题"},
        {"ORA-12170", "TNS:连接超时", 
         "连接超时，可能的原因：\n"
         "1. 网络延迟或不稳定\n"
         "2. 防火墙超时设置\n"
         "3. 服务器负载过高"},
        {"SP2-0751", "无法连接到Oracle", 
         "无法连接到Oracle，可能的原因：\n"
         "1. Oracle客户端未正确安装\n"
         "2. ORACLE_HOME环境变量未设置\n"
         "3. PATH中缺少Oracle客户端路径"},
        {"'sqlplus' 不是内部或外部命令", "sqlplus命令不存在", 
         "未找到sqlplus命令，可能的原因：\n"
         "1. Oracle客户端未安装\n"
         "2. Oracle客户端未正确配置环境变量\n"
         "3. ORACLE_HOME/bin未添加到PATH中\n"
         "建议：检查Oracle客户端安装和环境变量配置"},
        {"'sqlplus' is not recognized", "sqlplus命令不存在", 
         "未找到sqlplus命令，可能的原因：\n"
         "1. Oracle客户端未安装\n"
         "2. Oracle客户端未正确配置环境变量\n"
         "3. ORACLE_HOME/bin未添加到PATH中\n"
         "建议：检查Oracle客户端安装和环境变量配置"},
    };
    
    int num_patterns = sizeof(error_patterns) / sizeof(error_patterns[0]);
    for (int i = 0; i < num_patterns; i++) {
        if (strstr(output, error_patterns[i].pattern)) {
            strcpy(error_title, error_patterns[i].title);
            strcpy(error_msg, error_patterns[i].solution);
            return;
        }
    }
    
    if (strstr(output, "ERROR") || strstr(output, "error")) {
        char temp[4096];
        strcpy(temp, output);
        char* line = strtok(temp, "\n");
        char error_lines[1024] = "";
        int count = 0;
        
        while (line && count < 5) {
            if (strstr(line, "ORA-") || strstr(line, "SP2-") || strstr(line, "ERROR")) {
                if (count > 0) strcat(error_lines, "\n");
                strncat(error_lines, line, 200);
                count++;
            }
            line = strtok(NULL, "\n");
        }
        
        strcpy(error_title, "连接失败");
        if (count > 0) {
            sprintf(error_msg, "连接数据库失败，错误信息：\n%s\n\n请检查输入的连接信息是否正确。", error_lines);
        } else {
            strncpy(error_lines, output, 200);
            error_lines[200] = '\0';
            sprintf(error_msg, "连接数据库失败，错误信息：\n%s\n\n请检查输入的连接信息是否正确。", error_lines);
        }
        return;
    }
    
    strcpy(error_title, "连接失败");
    strcpy(error_msg, "连接数据库失败，请检查：\n"
        "1. 服务名是否正确\n"
        "2. 用户名和密码是否正确\n"
        "3. 网络是否通畅\n"
        "4. 数据库是否正常运行");
}

BOOL oci_test_connection(const char* service, const char* username, const char* password, char* version, int* major_version) {
    char error_title[256];
    char error_msg[2048];
    return oci_test_connection_ex(service, username, password, version, major_version, error_title, error_msg);
}

BOOL oci_test_connection_ex(const char* service, const char* username, const char* password, 
                           char* version, int* major_version, char* error_title, char* error_msg) {
    char sql[512];
    char output[4096];
    char cmd[1024];
    char temp_sql[1024];
    
    sprintf(temp_sql, "%s\\temp_query_%d.sql", getenv("TEMP"), _getpid());
    
    sprintf(sql, "SELECT banner FROM v$version WHERE banner LIKE 'Oracle%';");
    
    sprintf(cmd, "sqlplus -S %s/%s@%s @%s", 
            username, password, service, temp_sql);
    
    FILE* f = fopen(temp_sql, "w");
    if (!f) {
        strcpy(error_title, "文件错误");
        strcpy(error_msg, "无法创建临时文件，请检查TEMP环境变量和磁盘权限。");
        return FALSE;
    }
    fprintf(f, "%s\nEXIT;\n", sql);
    fclose(f);
    
    int timeout = 0;
    if (!execute_command_timeout(cmd, output, sizeof(output), 30000, &timeout)) {
        oci_analyze_error(output, timeout, error_title, error_msg);
        remove(temp_sql);
        return FALSE;
    }
    
    char* ptr = strstr(output, "Oracle Database");
    if (ptr) {
        char* end = strstr(ptr, "\n");
        if (end) *end = '\0';
        strncpy(version, ptr, 63);
        version[63] = '\0';
        
        if (parse_version(version, major_version)) {
            remove(temp_sql);
            return TRUE;
        }
    }
    
    ptr = strstr(output, "Oracle");
    if (ptr) {
        char* end = strstr(ptr, "\n");
        if (end) *end = '\0';
        strncpy(version, ptr, 63);
        version[63] = '\0';
        *major_version = 10;
        remove(temp_sql);
        return TRUE;
    }
    
    oci_analyze_error(output, 0, error_title, error_msg);
    remove(temp_sql);
    return FALSE;
}

BOOL oci_get_table_list(const char* service, const char* username, const char* password, char*** tables, int* count) {
    char sql[512];
    char output[8192];
    char cmd[1024];
    
    sprintf(sql, "SELECT table_name FROM user_tables ORDER BY table_name;");
    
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
    
    char* lines[512];
    int line_count = 0;
    char* token = strtok(output, "\n");
    
    while (token && line_count < 512) {
        size_t len = strlen(token);
        while (len > 0 && (token[len-1] == '\r' || token[len-1] == ' ' || token[len-1] == '\t')) {
            token[len-1] = '\0';
            len--;
        }
        while (len > 0 && (token[0] == ' ' || token[0] == '\t')) {
            token++;
            len--;
        }
        
        if (len > 0 && strcmp(token, "TABLE_NAME") != 0 && 
            strstr(token, "----------") == NULL && 
            strstr(token, "USER_TABLES") == NULL) {
            lines[line_count] = malloc(len + 1);
            strcpy(lines[line_count], token);
            line_count++;
        }
        token = strtok(NULL, "\n");
    }
    
    *count = line_count;
    *tables = malloc(line_count * sizeof(char*));
    for (int i = 0; i < line_count; i++) {
        (*tables)[i] = lines[i];
    }
    
    remove(temp_sql);
    return TRUE;
}