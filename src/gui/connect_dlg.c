#include "connect_dlg.h"
#include "../db/oci_connect.h"
#include "../resource.h"
#include <stdio.h>
#include <string.h>

static DBConnection* pConn = NULL;

INT_PTR CALLBACK ConnectDialogProc(HWND hwndDlg, UINT uMsg, WPARAM wParam, LPARAM lParam) {
    switch (uMsg) {
        case WM_INITDIALOG: {
            pConn = (DBConnection*)lParam;
            
            if (pConn->service[0] != '\0') {
                SetDlgItemText(hwndDlg, IDC_EDIT_SERVICE, pConn->service);
            }
            if (pConn->username[0] != '\0') {
                SetDlgItemText(hwndDlg, IDC_EDIT_USERNAME, pConn->username);
            }
            
            return TRUE;
        }
        case WM_COMMAND:
            switch (LOWORD(wParam)) {
                case IDC_BTN_TEST: {
                    char service[256], username[128], password[128];
                    char version[64];
                    int major_version;
                    char error_title[256];
                    char error_msg[2048];
                    
                    GetDlgItemText(hwndDlg, IDC_EDIT_SERVICE, service, sizeof(service));
                    GetDlgItemText(hwndDlg, IDC_EDIT_USERNAME, username, sizeof(username));
                    GetDlgItemText(hwndDlg, IDC_EDIT_PASSWORD, password, sizeof(password));
                    
                    if (strlen(service) == 0) {
                        MessageBox(hwndDlg, "请输入服务名", "提示", MB_OK | MB_ICONWARNING);
                        break;
                    }
                    if (strlen(username) == 0) {
                        MessageBox(hwndDlg, "请输入用户名", "提示", MB_OK | MB_ICONWARNING);
                        break;
                    }
                    if (strlen(password) == 0) {
                        MessageBox(hwndDlg, "请输入密码", "提示", MB_OK | MB_ICONWARNING);
                        break;
                    }
                    
                    if (oci_test_connection_ex(service, username, password, version, &major_version, 
                                              error_title, error_msg)) {
                        char msg[256];
                        sprintf(msg, "连接成功！\n数据库版本: %s", version);
                        MessageBox(hwndDlg, msg, "测试连接", MB_OK | MB_ICONINFORMATION);
                    } else {
                        MessageBox(hwndDlg, error_msg, error_title, MB_OK | MB_ICONERROR);
                    }
                    break;
                }
                case IDC_BTN_OK: {
                    char service[256], username[128], password[128];
                    char version[64];
                    int major_version;
                    char error_title[256];
                    char error_msg[2048];
                    
                    GetDlgItemText(hwndDlg, IDC_EDIT_SERVICE, service, sizeof(service));
                    GetDlgItemText(hwndDlg, IDC_EDIT_USERNAME, username, sizeof(username));
                    GetDlgItemText(hwndDlg, IDC_EDIT_PASSWORD, password, sizeof(password));
                    
                    if (strlen(service) == 0) {
                        MessageBox(hwndDlg, "请输入服务名", "提示", MB_OK | MB_ICONWARNING);
                        break;
                    }
                    if (strlen(username) == 0) {
                        MessageBox(hwndDlg, "请输入用户名", "提示", MB_OK | MB_ICONWARNING);
                        break;
                    }
                    if (strlen(password) == 0) {
                        MessageBox(hwndDlg, "请输入密码", "提示", MB_OK | MB_ICONWARNING);
                        break;
                    }
                    
                    if (oci_test_connection_ex(service, username, password, version, &major_version, 
                                              error_title, error_msg)) {
                        strcpy(pConn->service, service);
                        strcpy(pConn->username, username);
                        strcpy(pConn->password, password);
                        strcpy(pConn->version, version);
                        pConn->major_version = major_version;
                        EndDialog(hwndDlg, IDOK);
                    } else {
                        MessageBox(hwndDlg, error_msg, error_title, MB_OK | MB_ICONERROR);
                    }
                    break;
                }
                case IDC_BTN_CANCEL:
                    EndDialog(hwndDlg, IDCANCEL);
                    break;
            }
            break;
        default:
            return FALSE;
    }
    return TRUE;
}

BOOL show_connect_dialog(HWND parent, DBConnection* conn) {
    HWND hDlg = CreateDialogParam(
        GetModuleHandle(NULL),
        MAKEINTRESOURCE(100),
        parent,
        ConnectDialogProc,
        (LPARAM)conn
    );
    
    if (!hDlg) {
        hDlg = CreateWindowEx(
            0,
            "DIALOG",
            "连接数据库",
            WS_OVERLAPPED | WS_CAPTION | WS_SYSMENU | DS_MODALFRAME,
            CW_USEDEFAULT, CW_USEDEFAULT, 350, 220,
            parent,
            NULL,
            GetModuleHandle(NULL),
            NULL
        );
        
        if (!hDlg) return FALSE;
        
        SetWindowPos(hDlg, HWND_TOPMOST, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE);
        
        CreateWindow("STATIC", "服务名:", WS_CHILD | WS_VISIBLE, 20, 30, 60, 20, hDlg, NULL, NULL, NULL);
        HWND hService = CreateWindow("EDIT", "", WS_CHILD | WS_VISIBLE | WS_BORDER | ES_AUTOHSCROLL, 80, 30, 240, 25, hDlg, (HMENU)IDC_EDIT_SERVICE, NULL, NULL);
        
        CreateWindow("STATIC", "用户名:", WS_CHILD | WS_VISIBLE, 20, 65, 60, 20, hDlg, NULL, NULL, NULL);
        HWND hUser = CreateWindow("EDIT", "", WS_CHILD | WS_VISIBLE | WS_BORDER | ES_AUTOHSCROLL, 80, 65, 240, 25, hDlg, (HMENU)IDC_EDIT_USERNAME, NULL, NULL);
        
        CreateWindow("STATIC", "密码:", WS_CHILD | WS_VISIBLE, 20, 100, 60, 20, hDlg, NULL, NULL, NULL);
        HWND hPass = CreateWindow("EDIT", "", WS_CHILD | WS_VISIBLE | WS_BORDER | ES_AUTOHSCROLL | ES_PASSWORD, 80, 100, 240, 25, hDlg, (HMENU)IDC_EDIT_PASSWORD, NULL, NULL);
        
        CreateWindow("BUTTON", "测试连接", WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON, 20, 140, 100, 30, hDlg, (HMENU)IDC_BTN_TEST, NULL, NULL);
        CreateWindow("BUTTON", "确定", WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON, 130, 140, 90, 30, hDlg, (HMENU)IDC_BTN_OK, NULL, NULL);
        CreateWindow("BUTTON", "取消", WS_CHILD | WS_VISIBLE | BS_PUSHBUTTON, 230, 140, 90, 30, hDlg, (HMENU)IDC_BTN_CANCEL, NULL, NULL);
        
        if (conn->service[0] != '\0') SetWindowText(hService, conn->service);
        if (conn->username[0] != '\0') SetWindowText(hUser, conn->username);
        
        ShowWindow(hDlg, SW_SHOW);
        
        MSG msg;
        while (GetMessage(&msg, NULL, 0, 0)) {
            if (!IsDialogMessage(hDlg, &msg)) {
                TranslateMessage(&msg);
                DispatchMessage(&msg);
            }
            if (msg.hwnd == hDlg && msg.message == WM_COMMAND && 
                (LOWORD(msg.wParam) == IDC_BTN_OK || LOWORD(msg.wParam) == IDC_BTN_CANCEL)) {
                
                if (LOWORD(msg.wParam) == IDC_BTN_OK) {
                    char service[256], username[128], password[128];
                    char version[64];
                    int major_version;
                    
                    GetWindowText(hService, service, sizeof(service));
                    GetWindowText(hUser, username, sizeof(username));
                    GetWindowText(hPass, password, sizeof(password));
                    
                    if (oci_test_connection(service, username, password, version, &major_version)) {
                        strcpy(conn->service, service);
                        strcpy(conn->username, username);
                        strcpy(conn->password, password);
                        strcpy(conn->version, version);
                        conn->major_version = major_version;
                        DestroyWindow(hDlg);
                        return TRUE;
                    } else {
                        MessageBox(hDlg, "连接失败，请检查服务名、用户名和密码", 
                                   "连接数据库", MB_OK | MB_ICONERROR);
                    }
                } else {
                    DestroyWindow(hDlg);
                    return FALSE;
                }
            }
            if (msg.message == WM_DESTROY && msg.hwnd == hDlg) {
                return FALSE;
            }
        }
    }
    
    return FALSE;
}