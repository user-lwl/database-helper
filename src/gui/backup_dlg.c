#include "backup_dlg.h"
#include "../db/oci_connect.h"
#include "../util/cmd_exec.h"
#include "../util/file_utils.h"
#include "../resource.h"
#include <stdio.h>
#include <string.h>
#include <stdlib.h>

static DBConnection* pConn = NULL;
static char** table_list = NULL;
static int table_count = 0;

INT_PTR CALLBACK BackupDialogProc(HWND hwndDlg, UINT uMsg, WPARAM wParam, LPARAM lParam) {
    switch (uMsg) {
        case WM_INITDIALOG: {
            pConn = (DBConnection*)lParam;
            
            HWND hList = GetDlgItem(hwndDlg, IDC_LIST_TABLES);
            SendMessage(hList, LVM_SETEXTENDEDLISTVIEWSTYLE, 0, LVS_EX_CHECKBOXES);
            
            if (oci_get_table_list(pConn->service, pConn->username, pConn->password, 
                                   &table_list, &table_count)) {
                for (int i = 0; i < table_count; i++) {
                    LVITEM lvi = {0};
                    lvi.mask = LVIF_TEXT;
                    lvi.pszText = table_list[i];
                    lvi.iItem = i;
                    ListView_InsertItem(hList, &lvi);
                }
            }
            
            CheckRadioButton(hwndDlg, IDC_RADIO_FULL, IDC_RADIO_TABLES, IDC_RADIO_FULL);
            
            return TRUE;
        }
        case WM_COMMAND:
            switch (LOWORD(wParam)) {
                case IDC_RADIO_FULL:
                case IDC_RADIO_TABLES: {
                    HWND hList = GetDlgItem(hwndDlg, IDC_LIST_TABLES);
                    EnableWindow(hList, (LOWORD(wParam) == IDC_RADIO_TABLES));
                    break;
                }
                case IDC_BTN_BROWSE_OUTPUT: {
                    char path[MAX_PATH] = "";
                    if (select_file_dialog(hwndDlg, "选择备份文件", 
                                           "DMP文件 (*.dmp)\0*.dmp\0所有文件 (*.*)\0*.*\0", 
                                           path, sizeof(path), TRUE)) {
                        SetDlgItemText(hwndDlg, IDC_EDIT_OUTPUT, path);
                    }
                    break;
                }
                case IDC_BTN_START_BACKUP: {
                    char output_path[MAX_PATH];
                    GetDlgItemText(hwndDlg, IDC_EDIT_OUTPUT, output_path, sizeof(output_path));
                    
                    if (strlen(output_path) == 0) {
                        MessageBox(hwndDlg, "请选择输出文件", "提示", MB_OK | MB_ICONWARNING);
                        return TRUE;
                    }
                    
                    char* ext = strrchr(output_path, '.');
                    if (!ext || strcmp(ext, ".dmp") != 0) {
                        strcat(output_path, ".dmp");
                    }
                    
                    int radio = GetCheckedRadioButton(hwndDlg, IDC_RADIO_FULL, IDC_RADIO_TABLES);
                    
                    if (radio == IDC_RADIO_TABLES) {
                        HWND hList = GetDlgItem(hwndDlg, IDC_LIST_TABLES);
                        int checked_count = 0;
                        char tables[4096] = "";
                        
                        for (int i = 0; i < table_count; i++) {
                            if (ListView_GetCheckState(hList, i)) {
                                if (checked_count > 0) strcat(tables, ",");
                                strcat(tables, table_list[i]);
                                checked_count++;
                            }
                        }
                        
                        if (checked_count == 0) {
                            MessageBox(hwndDlg, "请至少选择一个表", "提示", MB_OK | MB_ICONWARNING);
                            return TRUE;
                        }
                        
                        if (file_exists(output_path)) {
                            if (MessageBox(hwndDlg, "文件已存在，是否覆盖？", "提示", 
                                           MB_YESNO | MB_ICONWARNING) != IDYES) {
                                return TRUE;
                            }
                        }
                        
                        char log[8192];
                        if (execute_backup(pConn->service, pConn->username, pConn->password, 
                                           output_path, tables, checked_count, 
                                           pConn->major_version, log)) {
                            MessageBox(hwndDlg, "备份成功！", "完成", MB_OK | MB_ICONINFORMATION);
                        } else {
                            char msg[8192];
                            sprintf(msg, "备份失败:\n%s", log);
                            MessageBox(hwndDlg, msg, "错误", MB_OK | MB_ICONERROR);
                        }
                    } else {
                        if (file_exists(output_path)) {
                            if (MessageBox(hwndDlg, "文件已存在，是否覆盖？", "提示", 
                                           MB_YESNO | MB_ICONWARNING) != IDYES) {
                                return TRUE;
                            }
                        }
                        
                        char log[8192];
                        if (execute_backup(pConn->service, pConn->username, pConn->password, 
                                           output_path, NULL, 0, 
                                           pConn->major_version, log)) {
                            MessageBox(hwndDlg, "备份成功！", "完成", MB_OK | MB_ICONINFORMATION);
                        } else {
                            char msg[8192];
                            sprintf(msg, "备份失败:\n%s", log);
                            MessageBox(hwndDlg, msg, "错误", MB_OK | MB_ICONERROR);
                        }
                    }
                    
                    EndDialog(hwndDlg, IDOK);
                    break;
                }
            }
            break;
        case WM_DESTROY: {
            if (table_list) {
                for (int i = 0; i < table_count; i++) {
                    free(table_list[i]);
                }
                free(table_list);
                table_list = NULL;
            }
            break;
        }
        default:
            return FALSE;
    }
    return TRUE;
}

BOOL show_backup_dialog(HWND parent, DBConnection* conn) {
    HWND hDlg = CreateWindowEx(
        0,
        "DIALOG",
        "数据库备份",
        WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | DS_MODALFRAME,
        CW_USEDEFAULT, CW_USEDEFAULT, 500, 400,
        parent,
        NULL,
        GetModuleHandle(NULL),
        NULL
    );
    
    if (!hDlg) return FALSE;
    
    SetWindowPos(hDlg, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE);
    
    CreateWindow("BUTTON", "全库备份", WS_CHILD | WS_VISIBLE | BS_AUTORADIOBUTTON | WS_GROUP, 
                 20, 20, 100, 25, hDlg, (HMENU)IDC_RADIO_FULL, NULL, NULL);
    CreateWindow("BUTTON", "指定表备份", WS_CHILD | WS_VISIBLE | BS_AUTORADIOBUTTON, 
                 140, 20, 100, 25, hDlg, (HMENU)IDC_RADIO_TABLES, NULL, NULL);
    
    CreateWindow("STATIC", "选择要备份的表:", WS_CHILD | WS_VISIBLE, 20, 55, 120, 20, hDlg, NULL, NULL, NULL);
    
    HWND hList = CreateWindow("SysListView32", "", 
        WS_CHILD | WS_VISIBLE | WS_BORDER | LVS_REPORT | LVS_SINGLESEL | LVS_SHOWSELALWAYS,
        20, 80, 450, 200, hDlg, (HMENU)IDC_LIST_TABLES, NULL, NULL);
    
    ListView_SetExtendedListViewStyle(hList, LVS_EX_CHECKBOXES);
    LVCOLUMN lvc = {0};
    lvc.mask = LVCF_TEXT | LVCF_WIDTH;
    lvc.cx = 440;
    lvc.pszText = "表名";
    ListView_InsertColumn(hList, 0, &lvc);
    
    if (oci_get_table_list(conn->service, conn->username, conn->password, &table_list, &table_count)) {
        for (int i = 0; i < table_count; i++) {
            LVITEM lvi = {0};
            lvi.mask = LVIF_TEXT;
            lvi.pszText = table_list[i];
            lvi.iItem = i;
            ListView_InsertItem(hList, &lvi);
        }
    }
    
    CreateWindow("STATIC", "输出文件:", WS_CHILD | WS_VISIBLE, 20, 300, 60, 20, hDlg, NULL, NULL, NULL);
    HWND hOutput = CreateWindow("EDIT", "", WS_CHILD | WS_VISIBLE | WS_BORDER | ES_AUTOHSCROLL, 
                                80, 300, 320, 25, hDlg, (HMENU)IDC_EDIT_OUTPUT, NULL, NULL);
    
    CreateWindow("BUTTON", "浏览...", WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON, 410, 300, 60, 25, hDlg, 
                 (HMENU)IDC_BTN_BROWSE_OUTPUT, NULL, NULL);
    CreateWindow("BUTTON", "开始备份", WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON, 180, 340, 140, 35, hDlg, 
                 (HMENU)IDC_BTN_START_BACKUP, NULL, NULL);
    
    CheckRadioButton(hDlg, IDC_RADIO_FULL, IDC_RADIO_TABLES, IDC_RADIO_FULL);
    EnableWindow(hList, FALSE);
    
    ShowWindow(hDlg, SW_SHOW);
    
    MSG msg;
    while (GetMessage(&msg, NULL, 0, 0)) {
        if (!IsDialogMessage(hDlg, &msg)) {
            TranslateMessage(&msg);
            DispatchMessage(&msg);
        }
        
        if (msg.hwnd == hDlg && msg.message == WM_COMMAND) {
            switch (LOWORD(msg.wParam)) {
                case IDC_RADIO_FULL:
                case IDC_RADIO_TABLES:
                    EnableWindow(hList, (LOWORD(msg.wParam) == IDC_RADIO_TABLES));
                    break;
                case IDC_BTN_BROWSE_OUTPUT: {
                    char path[MAX_PATH] = "";
                    if (select_file_dialog(hDlg, "选择备份文件", 
                                           "DMP文件 (*.dmp)\0*.dmp\0所有文件 (*.*)\0*.*\0", 
                                           path, sizeof(path), TRUE)) {
                        SetWindowText(hOutput, path);
                    }
                    break;
                }
                case IDC_BTN_START_BACKUP: {
                    char output_path[MAX_PATH];
                    GetWindowText(hOutput, output_path, sizeof(output_path));
                    
                    if (strlen(output_path) == 0) {
                        MessageBox(hDlg, "请选择输出文件", "提示", MB_OK | MB_ICONWARNING);
                        break;
                    }
                    
                    char* ext = strrchr(output_path, '.');
                    if (!ext || strcmp(ext, ".dmp") != 0) {
                        strcat(output_path, ".dmp");
                    }
                    
                    int radio = GetCheckedRadioButton(hDlg, IDC_RADIO_FULL, IDC_RADIO_TABLES);
                    
                    if (radio == IDC_RADIO_TABLES) {
                        int checked_count = 0;
                        char tables[4096] = "";
                        
                        for (int i = 0; i < table_count; i++) {
                            if (ListView_GetCheckState(hList, i)) {
                                if (checked_count > 0) strcat(tables, ",");
                                strcat(tables, table_list[i]);
                                checked_count++;
                            }
                        }
                        
                        if (checked_count == 0) {
                            MessageBox(hDlg, "请至少选择一个表", "提示", MB_OK | MB_ICONWARNING);
                            break;
                        }
                        
                        if (file_exists(output_path)) {
                            if (MessageBox(hDlg, "文件已存在，是否覆盖？", "提示", 
                                           MB_YESNO | MB_ICONWARNING) != IDYES) {
                                break;
                            }
                        }
                        
                        char log[8192];
                        if (execute_backup(conn->service, conn->username, conn->password, 
                                           output_path, tables, checked_count, 
                                           conn->major_version, log)) {
                            MessageBox(hDlg, "备份成功！", "完成", MB_OK | MB_ICONINFORMATION);
                        } else {
                            char msg_buf[8192];
                            sprintf(msg_buf, "备份失败:\n%s", log);
                            MessageBox(hDlg, msg_buf, "错误", MB_OK | MB_ICONERROR);
                        }
                    } else {
                        if (file_exists(output_path)) {
                            if (MessageBox(hDlg, "文件已存在，是否覆盖？", "提示", 
                                           MB_YESNO | MB_ICONWARNING) != IDYES) {
                                break;
                            }
                        }
                        
                        char log[8192];
                        if (execute_backup(conn->service, conn->username, conn->password, 
                                           output_path, NULL, 0, 
                                           conn->major_version, log)) {
                            MessageBox(hDlg, "备份成功！", "完成", MB_OK | MB_ICONINFORMATION);
                        } else {
                            char msg_buf[8192];
                            sprintf(msg_buf, "备份失败:\n%s", log);
                            MessageBox(hDlg, msg_buf, "错误", MB_OK | MB_ICONERROR);
                        }
                    }
                    
                    goto cleanup;
                }
            }
        }
        
        if (msg.message == WM_DESTROY && msg.hwnd == hDlg) {
            goto cleanup;
        }
    }
    
cleanup:
    if (table_list) {
        for (int i = 0; i < table_count; i++) free(table_list[i]);
        free(table_list);
        table_list = NULL;
    }
    DestroyWindow(hDlg);
    return TRUE;
}