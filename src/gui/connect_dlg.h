#ifndef CONNECT_DLG_H
#define CONNECT_DLG_H

#include <windows.h>
#include "../db/oci_connect.h"

INT_PTR CALLBACK ConnectDialogProc(HWND hwndDlg, UINT uMsg, WPARAM wParam, LPARAM lParam);
BOOL show_connect_dialog(HWND parent, DBConnection* conn);

#endif