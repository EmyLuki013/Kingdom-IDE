#include <windows.h>
#include <string>
#include "App.h"

int WINAPI wWinMain(HINSTANCE hInstance, HINSTANCE hPrevInstance, PWSTR pCmdLine, int nCmdShow) {
    std::string arg;
    if (pCmdLine && *pCmdLine) {
        int len = WideCharToMultiByte(CP_UTF8, 0, pCmdLine, -1, NULL, 0, NULL, NULL);
        if (len > 1) {
            arg.resize(len - 1);
            WideCharToMultiByte(CP_UTF8, 0, pCmdLine, -1, &arg[0], len, NULL, NULL);
            if (!arg.empty() && arg.front() == '"' && arg.back() == '"') {
                arg = arg.substr(1, arg.size() - 2);
            }
        }
    }

    if (!InitIDE(true, arg)) {
        MessageBoxA(NULL, "Python não encontrado no caminho especificado", "Erro", MB_ICONERROR);
        return 1;
    }

    return 0;
}