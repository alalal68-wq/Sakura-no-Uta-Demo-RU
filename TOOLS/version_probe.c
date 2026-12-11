#define UNICODE
#define _UNICODE
#include <windows.h>
#include <stdio.h>

typedef int (WINAPI *get_version_fn)(void);
static HMODULE original;
static get_version_fn get_version;

static DWORD WINAPI initialize(LPVOID parameter) {
    (void)parameter;
    wchar_t path[MAX_PATH];
    HMODULE self;
    GetModuleHandleExW(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS | GET_MODULE_HANDLE_EX_FLAG_UNCHANGED_REFCOUNT,
        (LPCWSTR)&initialize, &self);
    GetModuleFileNameW(self, path, MAX_PATH);
    wchar_t *slash = wcsrchr(path, L'\\');
    if (slash) *slash = L'\0';
    wcscat_s(path, MAX_PATH, L"\\RussianPatchTest.loaded.txt");
    HANDLE file = CreateFileW(path, GENERIC_WRITE, FILE_SHARE_READ, NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    if (file != INVALID_HANDLE_VALUE) {
        char message[512];
        int size = snprintf(message, sizeof(message), "RussianPatchTest loaded. PID=%lu BeingDebugged=%u\r\n",
            GetCurrentProcessId(), (unsigned)*((BYTE *)__readgsqword(0x60) + 2));
        DWORD written;
        WriteFile(file, message, size, &written, NULL);
        CloseHandle(file);
    }
    return 0;
}

BOOL WINAPI DllMain(HINSTANCE instance, DWORD reason, LPVOID reserved) {
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(instance);
        wchar_t path[MAX_PATH];
        GetSystemDirectoryW(path, MAX_PATH);
        wcscat_s(path, MAX_PATH, L"\\version.dll");
        original = LoadLibraryW(path);
        if (original) get_version = (get_version_fn)GetProcAddress(original, "GetFileVersionInfoSizeW");
        HANDLE thread = CreateThread(NULL, 0, initialize, NULL, 0, NULL);
        if (thread) CloseHandle(thread);
    } else if (reason == DLL_PROCESS_DETACH && original) {
        FreeLibrary(original);
    }
    return TRUE;
}
