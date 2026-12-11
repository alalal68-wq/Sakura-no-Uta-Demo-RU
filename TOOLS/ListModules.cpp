#define UNICODE
#define _UNICODE
#include <windows.h>
#include <psapi.h>
#include <stdio.h>

#pragma comment(lib, "psapi.lib")

int wmain(int argc, wchar_t **argv) {
    if (argc != 3) return 2;
    DWORD pid = wcstoul(argv[1], NULL, 10);
    FILE *f = _wfopen(argv[2], L"w, ccs=UTF-8");
    if (!f) return 3;
    HANDLE process = OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, FALSE, pid);
    if (!process) {
        fwprintf(f, L"OpenProcess failed: %lu\n", GetLastError());
        fclose(f);
        return 4;
    }
    HMODULE modules[1024];
    DWORD needed = 0;
    if (!EnumProcessModules(process, modules, sizeof(modules), &needed)) {
        fwprintf(f, L"EnumProcessModules failed: %lu\n", GetLastError());
    } else {
        DWORD count = min(needed / sizeof(HMODULE), 1024);
        for (DWORD i = 0; i < count; ++i) {
            wchar_t path[MAX_PATH] = {0};
            MODULEINFO info = {0};
            GetModuleFileNameExW(process, modules[i], path, MAX_PATH);
            GetModuleInformation(process, modules[i], &info, sizeof(info));
            fwprintf(f, L"base=%p size=%lu path=%ls\n", info.lpBaseOfDll, info.SizeOfImage, path);
        }
    }
    CloseHandle(process);
    fclose(f);
    return 0;
}
