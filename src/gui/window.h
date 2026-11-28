#ifndef WINDOW_H
#define WINDOW_H

#include <windows.h>
#include "../db/oci_connect.h"

extern DBConnection g_conn;

HWND create_main_window(HINSTANCE hInstance, int nCmdShow);
LRESULT CALLBACK WndProc(HWND hwnd, UINT msg, WPARAM wParam, LPARAM lParam);
void set_connection_status(HWND hwnd, const char* status);

#endif