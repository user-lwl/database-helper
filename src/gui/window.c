#include "window.h"
#include "connect_dlg.h"
#include "backup_dlg.h"
#include "restore_dlg.h"
#include "../resource.h"
#include <stdio.h>
#include <string.h>

DBConnection g_conn = {0};

HMENU hMenu;

HWND create_main_window(HINSTANCE hInstance, int nCmdShow) {
    WNDCLASSEX wc = {0};
    wc.cbSize = sizeof(WNDCLASSEX);
    wc.style = CS_HREDRAW | CS_VREDRAW;
    wc.lpfnWndProc = WndProc;
    wc.hInstance = hInstance;
    wc.hCursor = LoadCursor(NULL, IDC_ARROW);
    wc.hbrBackground = (HBRUSH)(COLOR_WINDOW + 1);
    wc.lpszClassName = "OracleHelperClass";
    
    RegisterClassEx(&wc);
    
    HWND hwnd = CreateWindowEx(
        0,
        "OracleHelperClass",
        "Oracle数据库备份还原工具",
        WS_OVERLAPPEDWINDOW,
        CW_USEDEFAULT, CW_USEDEFAULT, 600, 400,
        NULL, NULL, hInstance, NULL
    );
    
    hMenu = CreateMenu();
    HMENU hFileMenu = CreateMenu();
    AppendMenu(hFileMenu, MF_STRING, ID_FILE_CONNECT, "连接数据库(&C)");
    AppendMenu(hFileMenu, MF_SEPARATOR, 0, NULL);
    AppendMenu(hFileMenu, MF_STRING, ID_FILE_BACKUP, "备份(&B)");
    AppendMenu(hFileMenu, MF_STRING, ID_FILE_RESTORE, "还原(&R)");
    AppendMenu(hFileMenu, MF_SEPARATOR, 0, NULL);
    AppendMenu(hFileMenu, MF_STRING, ID_FILE_EXIT, "退出(&X)");
    AppendMenu(hMenu, MF_POPUP, (UINT_PTR)hFileMenu, "文件(&F)");
    
    HMENU hHelpMenu = CreateMenu();
    AppendMenu(hHelpMenu, MF_STRING, ID_HELP_ABOUT, "关于(&A)");
    AppendMenu(hMenu, MF_POPUP, (UINT_PTR)hHelpMenu, "帮助(&H)");
    
    SetMenu(hwnd, hMenu);
    
    ShowWindow(hwnd, nCmdShow);
    UpdateWindow(hwnd);
    
    return hwnd;
}

LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wParam, LPARAM lParam) {
    switch (msg) {
        case WM_COMMAND:
            switch (LOWORD(wParam)) {
                case ID_FILE_CONNECT: {
                    if (show_connect_dialog(hwnd, &g_conn)) {
                        char status[256];
                        sprintf(status, "已连接: %s@%s (%s)", 
                                g_conn.username, g_conn.service, g_conn.version);
                        set_connection_status(hwnd, status);
                    }
                    break;
                }
                case ID_FILE_BACKUP: {
                    if (g_conn.username[0] != '\0') {
                        show_backup_dialog(hwnd, &g_conn);
                    } else {
                        MessageBox(hwnd, "请先连接数据库", "提示", MB_OK | MB_ICONINFORMATION);
                    }
                    break;
                }
                case ID_FILE_RESTORE: {
                    if (g_conn.username[0] != '\0') {
                        show_restore_dialog(hwnd, &g_conn);
                    } else {
                        MessageBox(hwnd, "请先连接数据库", "提示", MB_OK | MB_ICONINFORMATION);
                    }
                    break;
                }
                case ID_FILE_EXIT:
                    DestroyWindow(hwnd);
                    break;
                case ID_HELP_ABOUT:
                    MessageBox(hwnd, "Oracle数据库备份还原工具\n版本 1.0\n支持Oracle 10g及以上版本", 
                               "关于", MB_OK | MB_ICONINFORMATION);
                    break;
            }
            break;
        case WM_DESTROY:
            PostQuitMessage(0);
            break;
        case WM_PAINT: {
            PAINTSTRUCT ps;
            HDC hdc = BeginPaint(hwnd, &ps);
            
            RECT rect;
            GetClientRect(hwnd, &rect);
            
            if (g_conn.username[0] != '\0') {
                char text[256];
                sprintf(text, "已连接到: %s@%s", g_conn.username, g_conn.service);
                DrawText(hdc, text, -1, &rect, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
            } else {
                DrawText(hdc, "请通过\"文件->连接数据库\"连接到Oracle数据库", 
                         -1, &rect, DT_CENTER | DT_VCENTER | DT_SINGLELINE);
            }
            
            EndPaint(hwnd, &ps);
            break;
        }
        default:
            return DefWindowProc(hwnd, msg, wParam, lParam);
    }
    return 0;
}

void set_connection_status(HWND hwnd, const char* status) {
    SetWindowText(hwnd, status);
    InvalidateRect(hwnd, NULL, TRUE);
}