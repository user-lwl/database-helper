#ifndef BACKUP_DLG_H
#define BACKUP_DLG_H

#include <windows.h>
#include "../db/oci_connect.h"

INT_PTR CALLBACK BackupDialogProc(HWND hwndDlg, UINT uMsg, WPARAM wParam, LPARAM lParam);
BOOL show_backup_dialog(HWND parent, DBConnection* conn);

#endif