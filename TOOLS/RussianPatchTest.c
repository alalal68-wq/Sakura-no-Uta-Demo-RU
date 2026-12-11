#define UNICODE
#define _UNICODE
#include <windows.h>
#include <intrin.h>
#include <stdio.h>
#include <wchar.h>

static DWORD WINAPI initialize(LPVOID parameter) {
    (void)parameter;
    wchar_t path[MAX_PATH];
    GetModuleFileNameW(GetModuleHandleW(L"RussianPatchTest.dll"), path, MAX_PATH);
    wchar_t *slash = wcsrchr(path, L'\\');
    if (slash) *slash = L'\0';
    wcscat_s(path, MAX_PATH, L"\\RussianPatchTest.loaded.txt");
    HANDLE file = CreateFileW(path, GENERIC_WRITE, FILE_SHARE_READ, NULL,
                              CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file != INVALID_HANDLE_VALUE) {
        char message[1024];
        int size = snprintf(message, sizeof(message),
            "RussianPatchTest loaded successfully.\r\nPID=%lu\r\nPebBeingDebugged=%u\r\n",
            GetCurrentProcessId(), (unsigned)*((BYTE *)__readgsqword(0x60) + 2));
        DWORD written;
        WriteFile(file, message, (DWORD)size, &written, NULL);
        CloseHandle(file);
    }
    return 0;
}

BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, LPVOID reserved) {
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(instance);
        HANDLE thread = CreateThread(NULL, 0, initialize, NULL, 0, NULL);
        if (thread) CloseHandle(thread);
    }
    return TRUE;
}
