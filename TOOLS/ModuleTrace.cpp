#define UNICODE
#define _UNICODE
#include <windows.h>
#include <stdio.h>
#include <wchar.h>

static FILE *logfile;
static void logline(const wchar_t *format, ...) {
    va_list args;
    va_start(args, format);
    vfwprintf(logfile, format, args);
    fputwc(L'\n', logfile);
    fflush(logfile);
    va_end(args);
}

static void log_context(const wchar_t *reason, DWORD pid, DWORD tid, const EXCEPTION_RECORD *er) {
    HANDLE thread = OpenThread(THREAD_GET_CONTEXT | THREAD_QUERY_INFORMATION, FALSE, tid);
    if (thread) {
        CONTEXT context = {0};
        context.ContextFlags = CONTEXT_CONTROL | CONTEXT_INTEGER;
        if (GetThreadContext(thread, &context)) {
            logline(L"%s pid=%lu tid=%lu exception=0x%08lX address=%p RIP=%p RSP=%p RAX=%p RCX=%p RDX=%p R8=%p R9=%p",
                reason, pid, tid, er ? er->ExceptionCode : 0, er ? er->ExceptionAddress : NULL,
                (void *)context.Rip, (void *)context.Rsp, (void *)context.Rax,
                (void *)context.Rcx, (void *)context.Rdx, (void *)context.R8, (void *)context.R9);
        }
        CloseHandle(thread);
    }
}

static BOOL enable_debug_privilege(void) {
    HANDLE token = NULL;
    if (!OpenProcessToken(GetCurrentProcess(), TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY, &token)) return FALSE;
    LUID luid;
    BOOL ok = LookupPrivilegeValueW(NULL, SE_DEBUG_NAME, &luid);
    if (ok) {
        TOKEN_PRIVILEGES privileges = {0};
        privileges.PrivilegeCount = 1;
        privileges.Privileges[0].Luid = luid;
        privileges.Privileges[0].Attributes = SE_PRIVILEGE_ENABLED;
        ok = AdjustTokenPrivileges(token, FALSE, &privileges, sizeof(privileges), NULL, NULL);
        if (GetLastError() != ERROR_SUCCESS) ok = FALSE;
    }
    CloseHandle(token);
    return ok;
}

int wmain(int argc, wchar_t **argv) {
    if (argc < 3) {
        fwprintf(stderr, L"Usage: ModuleTrace.exe <game-directory|pid:PID> <log-path> [milliseconds]\n");
        return 2;
    }
    DWORD duration = argc > 3 ? wcstoul(argv[3], NULL, 10) : 12000;
    BOOL attach = wcsncmp(argv[1], L"pid:", 4) == 0;
    DWORD attached_pid = attach ? wcstoul(argv[1] + 4, NULL, 10) : 0;
    wchar_t exe[MAX_PATH] = {0};
    if (!attach) swprintf(exe, MAX_PATH, L"%s\\sakuranouta_demo.exe", argv[1]);
    logfile = _wfopen(argv[2], L"w, ccs=UTF-8");
    if (!logfile) return 3;
    logline(L"Debug privilege enabled: %d", enable_debug_privilege());
    STARTUPINFOW si = {sizeof(si)};
    PROCESS_INFORMATION pi = {0};
    if (attach) {
        pi.dwProcessId = attached_pid;
        if (!DebugActiveProcess(attached_pid)) {
            logline(L"DebugActiveProcess failed: %lu", GetLastError());
            fclose(logfile);
            return 4;
        }
        logline(L"Attached pid=%lu", attached_pid);
    } else if (!CreateProcessW(exe, NULL, NULL, NULL, FALSE, DEBUG_PROCESS | DEBUG_ONLY_THIS_PROCESS,
                        NULL, argv[1], &si, &pi)) {
        logline(L"CreateProcess failed: %lu", GetLastError());
        fclose(logfile);
        return 4;
    } else {
        logline(L"Started pid=%lu exe=%ls", pi.dwProcessId, exe);
    }
    DWORD start = GetTickCount();
    BOOL active = TRUE;
    while (active && GetTickCount() - start < duration) {
        DEBUG_EVENT event = {0};
        DWORD wait = min(1000, duration - (GetTickCount() - start));
        if (!WaitForDebugEvent(&event, wait)) continue;
        DWORD status = DBG_CONTINUE;
        switch (event.dwDebugEventCode) {
        case CREATE_PROCESS_DEBUG_EVENT:
            logline(L"CREATE_PROCESS image=%p base=%p", event.u.CreateProcessInfo.lpImageName, event.u.CreateProcessInfo.lpBaseOfImage);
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
            log_context(L"EXCEPTION", event.dwProcessId, event.dwThreadId, &event.u.Exception.ExceptionRecord);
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
        if (attach) {
            logline(L"Trace duration reached; detaching from pid=%lu", pi.dwProcessId);
            DebugActiveProcessStop(pi.dwProcessId);
        } else {
            logline(L"Trace duration reached; terminating test process pid=%lu", pi.dwProcessId);
            TerminateProcess(pi.hProcess, 0x54524143);
            while (WaitForSingleObject(pi.hProcess, 2000) == WAIT_TIMEOUT) {}
        }
    }
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
    fclose(logfile);
    return 0;
}
