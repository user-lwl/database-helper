#ifndef FILE_UTILS_H
#define FILE_UTILS_H

#include <windows.h>

BOOL file_exists(const char* path);
const char* get_file_extension(const char* filename);
BOOL select_file_dialog(HWND parent, const char* title, const char* filter, 
                        char* path, int path_size, BOOL save);

#endif