#define UNICODE
#define _UNICODE
#include <windows.h>
#include <stdio.h>

static FILE *logfile;
static void logline(const wchar_t *format, ...) {
    va_list args;
    va_start(args, format);
    vfwprintf(logfile, format, args);
    fputwc(L'\n', logfile);
    fflush(logfile);
    va_end(args);
}

int wmain(int argc, wchar_t **argv) {
    if (argc < 4) {
        fwprintf(stderr, L"Usage: SteamDebugLaunch.exe <game-directory> <log-path> <steam-id> [milliseconds]\n");
        return 2;
    }
    DWORD duration = argc > 4 ? wcstoul(argv[4], NULL, 10) : 30000;
    wchar_t exe[MAX_PATH];
    swprintf(exe, MAX_PATH, L"%s\\sakuranouta_demo.exe", argv[1]);
    SetEnvironmentVariableW(L"SteamAppId", argv[3]);
    SetEnvironmentVariableW(L"SteamGameId", argv[3]);
    SetEnvironmentVariableW(L"SteamOverlayGameId", argv[3]);
    logfile = _wfopen(argv[2], L"w, ccs=UTF-8");
    if (!logfile) return 3;
    STARTUPINFOW si = {sizeof(si)};
    PROCESS_INFORMATION pi = {0};
    if (!CreateProcessW(exe, NULL, NULL, NULL, FALSE, DEBUG_PROCESS | DEBUG_ONLY_THIS_PROCESS,
                        NULL, argv[1], &si, &pi)) {
        logline(L"CreateProcess failed: %lu", GetLastError());
        fclose(logfile);
        return 4;
    }
    logline(L"Started pid=%lu exe=%ls SteamAppId=%ls", pi.dwProcessId, exe, argv[3]);
    DWORD start = GetTickCount();
    BOOL active = TRUE;
    while (active && GetTickCount() - start < duration) {
        DEBUG_EVENT event = {0};
        DWORD wait = min(1000, duration - (GetTickCount() - start));
        if (!WaitForDebugEvent(&event, wait)) continue;
        DWORD status = DBG_CONTINUE;
        switch (event.dwDebugEventCode) {
        case CREATE_PROCESS_DEBUG_EVENT:
            logline(L"CREATE_PROCESS base=%p", event.u.CreateProcessInfo.lpBaseOfImage);
            if (event.u.CreateProcessInfo.hFile) CloseHandle(event.u.CreateProcessInfo.hFile);
            break;
        case LOAD_DLL_DEBUG_EVENT:
            logline(L"LOAD_DLL base=%p", event.u.LoadDll.lpBaseOfDll);
            if (event.u.LoadDll.hFile) {
                wchar_t path[MAX_PATH] = {0};
                DWORD n = GetFinalPathNameByHandleW(event.u.LoadDll.hFile, path, MAX_PATH, FILE_NAME_NORMALIZED);
                if (n) logline(L"  path=%ls", path);
                CloseHandle(event.u.LoadDll.hFile);
            }
            break;
        case UNLOAD_DLL_DEBUG_EVENT:
            logline(L"UNLOAD_DLL base=%p", event.u.UnloadDll.lpBaseOfDll);
            break;
        case EXCEPTION_DEBUG_EVENT:
            logline(L"EXCEPTION code=0x%08lX address=%p first=%d", event.u.Exception.ExceptionRecord.ExceptionCode,
                    event.u.Exception.ExceptionRecord.ExceptionAddress, event.u.Exception.dwFirstChance);
            if (!event.u.Exception.dwFirstChance) status = DBG_EXCEPTION_NOT_HANDLED;
            break;
        case EXIT_PROCESS_DEBUG_EVENT:
            logline(L"EXIT_PROCESS code=%lu", event.u.ExitProcess.dwExitCode);
            active = FALSE;
            break;
        default:
            break;
        }
        ContinueDebugEvent(event.dwProcessId, event.dwThreadId, status);
    }
    if (active) {
        logline(L"Trace duration reached; detaching from pid=%lu", pi.dwProcessId);
        DebugActiveProcessStop(pi.dwProcessId);
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    fclose(logfile);
    return 0;
}
