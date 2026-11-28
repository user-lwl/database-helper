#include "restore_dlg.h"
#include "../db/oci_connect.h"
#include "../util/cmd_exec.h"
#include "../util/file_utils.h"
#include "../resource.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>

static DBConnection* pConn = NULL;

INT_PTR CALLBACK RestoreDialogProc(HWND hwndDlg, UINT uMsg, WPARAM wParam, LPARAM lParam) {
    switch (uMsg) {
        case WM_INITDIALOG: {
            pConn = (DBConnection*)lParam;
            return TRUE;
        }
        case WM_COMMAND:
            switch (LOWORD(wParam)) {
                case IDC_BTN_BROWSE_INPUT: {
                    char path[MAX_PATH] = "";
                    if (select_file_dialog(hwndDlg, "选择备份文件", 
                                           "DMP文件 (*.dmp)\0*.dmp\0所有文件 (*.*)\0*.*\0", 
                                           path, sizeof(path), FALSE)) {
                        SetDlgItemText(hwndDlg, IDC_EDIT_INPUT, path);
                    }
                    break;
                }
                case IDC_BTN_START_RESTORE: {
                    char input_path[MAX_PATH];
                    GetDlgItemText(hwndDlg, IDC_EDIT_INPUT, input_path, sizeof(input_path));
                    
                    if (strlen(input_path) == 0) {
                        MessageBox(hwndDlg, "请选择输入文件", "提示", MB_OK | MB_ICONWARNING);
                        return TRUE;
                    }
                    
                    if (!file_exists(input_path)) {
                        MessageBox(hwndDlg, "文件不存在", "提示", MB_OK | MB_ICONWARNING);
                        return TRUE;
                    }
                    
                    if (MessageBox(hwndDlg, "还原操作将覆盖现有数据，确定继续吗？", 
                                   "警告", MB_YESNO | MB_ICONWARNING) != IDYES) {
                        return TRUE;
                    }
                    
                    char log[8192];
                    if (execute_restore(pConn->service, pConn->username, pConn->password, 
                                        input_path, NULL, 0, 
                                        pConn->major_version, log)) {
                        MessageBox(hwndDlg, "还原成功！", "完成", MB_OK | MB_ICONINFORMATION);
                    } else {
                        char msg[8192];
                        sprintf(msg, "还原失败:\n%s", log);
                        MessageBox(hwndDlg, msg, "错误", MB_OK | MB_ICONERROR);
                    }
                    
                    EndDialog(hwndDlg, IDOK);
                    break;
                }
            }
            break;
        default:
            return FALSE;
    }
    return TRUE;
}

BOOL show_restore_dialog(HWND parent, DBConnection* conn) {
    HWND hDlg = CreateWindowEx(
        0,
        "DIALOG",
        "数据库还原",
        WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | DS_MODALFRAME,
        CW_USEDEFAULT, CW_USEDEFAULT, 400, 200,
        parent,
        NULL,
        GetModuleHandle(NULL),
        NULL
    );
    
    if (!hDlg) return FALSE;
    
    SetWindowPos(hDlg, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE);
    
    CreateWindow("STATIC", "备份文件:", WS_CHILD | WS_VISIBLE, 20, 40, 60, 20, hDlg, NULL, NULL, NULL);
    HWND hInput = CreateWindow("EDIT", "", WS_CHILD | WS_VISIBLE | WS_BORDER | ES_AUTOHSCROLL, 
                               80, 40, 240, 25, hDlg, (HMENU)IDC_EDIT_INPUT, NULL, NULL);
    
    CreateWindow("BUTTON", "浏览...", WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON, 330, 40, 60, 25, hDlg, 
                 (HMENU)IDC_BTN_BROWSE_INPUT, NULL, NULL);
    CreateWindow("BUTTON", "开始还原", WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON, 150, 90, 100, 35, hDlg, 
                 (HMENU)IDC_BTN_START_RESTORE, NULL, NULL);
    
    ShowWindow(hDlg, SW_SHOW);
    
    MSG msg;
    while (GetMessage(&msg, NULL, 0, 0)) {
        if (!IsDialogMessage(hDlg, &msg)) {
            TranslateMessage(&msg);
            DispatchMessage(&msg);
        }
        
        if (msg.hwnd == hDlg && msg.message == WM_COMMAND) {
            switch (LOWORD(msg.wParam)) {
                case IDC_BTN_BROWSE_INPUT: {
                    char path[MAX_PATH] = "";
                    if (select_file_dialog(hDlg, "选择备份文件", 
                                           "DMP文件 (*.dmp)\0*.dmp\0所有文件 (*.*)\0*.*\0", 
                                           path, sizeof(path), FALSE)) {
                        SetWindowText(hInput, path);
                    }
                    break;
                }
                case IDC_BTN_START_RESTORE: {
                    char input_path[MAX_PATH];
                    GetWindowText(hInput, input_path, sizeof(input_path));
                    
                    if (strlen(input_path) == 0) {
                        MessageBox(hDlg, "请选择输入文件", "提示", MB_OK | MB_ICONWARNING);
                        break;
                    }
                    
                    if (!file_exists(input_path)) {
                        MessageBox(hDlg, "文件不存在", "提示", MB_OK | MB_ICONWARNING);
                        break;
                    }
                    
                    if (MessageBox(hDlg, "还原操作将覆盖现有数据，确定继续吗？", 
                                   "警告", MB_YESNO | MB_ICONWARNING) != IDYES) {
                        break;
                    }
                    
                    char log[8192];
                    if (execute_restore(conn->service, conn->username, conn->password, 
                                        input_path, NULL, 0, 
                                        conn->major_version, log)) {
                        MessageBox(hDlg, "还原成功！", "完成", MB_OK | MB_ICONINFORMATION);
                    } else {
                        char msg_buf[8192];
                        sprintf(msg_buf, "还原失败:\n%s", log);
                        MessageBox(hDlg, msg_buf, "错误", MB_OK | MB_ICONERROR);
                    }
                    
                    DestroyWindow(hDlg);
                    return TRUE;
                }
            }
        }
        
        if (msg.message == WM_DESTROY && msg.hwnd == hDlg) {
            return FALSE;
        }
    }
    
    return FALSE;
}