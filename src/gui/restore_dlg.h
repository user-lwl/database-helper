#ifndef RESTORE_DLG_H
#define RESTORE_DLG_H

#include <windows.h>
#include "../db/oci_connect.h"

INT_PTR CALLBACK RestoreDialogProc(HWND hwndDlg, UINT uMsg, WPARAM wParam, LPARAM lParam);
BOOL show_restore_dialog(HWND parent, DBConnection* conn);

#endif