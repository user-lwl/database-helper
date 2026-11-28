#include "file_utils.h"
#include <stdio.h>
#include <string.h>

BOOL file_exists(const char* path) {
    FILE* f = fopen(path, "r");
    if (f) {
        fclose(f);
        return TRUE;
    }
    return FALSE;
}

const char* get_file_extension(const char* filename) {
    const char* ext = strrchr(filename, '.');
    if (ext) return ext;
    return "";
}

BOOL select_file_dialog(HWND parent, const char* title, const char* filter, 
                        char* path, int path_size, BOOL save) {
    OPENFILENAME ofn;
    char szFile[MAX_PATH];
    
    ZeroMemory(&ofn, sizeof(OPENFILENAME));
    ofn.lStructSize = sizeof(OPENFILENAME);
    ofn.hwndOwner = parent;
    ofn.lpstrFile = szFile;
    ofn.lpstrFile[0] = '\0';
    ofn.nMaxFile = MAX_PATH;
    ofn.lpstrFilter = filter;
    ofn.nFilterIndex = 1;
    ofn.lpstrFileTitle = NULL;
    ofn.nMaxFileTitle = 0;
    ofn.lpstrInitialDir = NULL;
    ofn.lpstrTitle = title;
    ofn.Flags = OFN_PATHMUSTEXIST | OFN_FILEMUSTEXIST | OFN_HIDEREADONLY;
    
    if (save) {
        ofn.Flags |= OFN_OVERWRITEPROMPT;
    }
    
    BOOL ret;
    if (save) {
        ret = GetSaveFileName(&ofn);
    } else {
        ret = GetOpenFileName(&ofn);
    }
    
    if (ret) {
        strncpy(path, szFile, path_size - 1);
        path[path_size - 1] = '\0';
    }
    
    return ret;
}