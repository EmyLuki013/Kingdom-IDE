#pragma once

#include <cstdio>
#include <iostream>
#include <string>
#include <windows.h>
#include "SimpleIni.h"

inline std::string GetExecutableDir() {
    char buffer[MAX_PATH];
    DWORD len = GetModuleFileNameA(NULL, buffer, MAX_PATH);
    if (len == 0 || len == MAX_PATH) return "";
    std::string path(buffer, len);
    size_t pos = path.find_last_of("\\/");
    return (pos == std::string::npos) ? "" : path.substr(0, pos);
}

inline bool FileExists(const std::string& path) {
    DWORD attrs = GetFileAttributesA(path.c_str());
    return (attrs != INVALID_FILE_ATTRIBUTES) && !(attrs & FILE_ATTRIBUTE_DIRECTORY);
}

bool ReadIDEConfig(std::string& entryMainScriptPython, std::string& pythonPath, std::string& configLoadedFrom) {
    std::string exeDir = GetExecutableDir();
    std::string configPath = exeDir + "\\..\\config.ini";

    CSimpleIniA ini;
    SI_Error rc = ini.LoadFile(configPath.c_str());
    if (rc < 0) {
        configPath = exeDir + "\\config.ini";
        rc = ini.LoadFile(configPath.c_str());
    }
    configLoadedFrom = (rc >= 0) ? configPath : "(nao encontrado)";

    entryMainScriptPython = ini.GetValue(
        "EnvironmentVariables",
        "EntryMainScriptPython",
        "..\\IDE\\src\\main.py"
    );

    pythonPath = ini.GetValue(
        "EnvironmentVariables",
        "PythonPath",
        "..\\IDE\\venv\\Scripts\\python.exe"
    );

    return rc >= 0;
}

bool InitIDE(bool hideConsole, const std::string& folderArg = "") {
    std::string entryMainScriptPython;
    std::string pythonPath;
    std::string configLoadedFrom;

    ReadIDEConfig(entryMainScriptPython, pythonPath, configLoadedFrom);

    std::string exeDir = GetExecutableDir();

    // ATENÇÃO: os caminhos do config.ini usam "..\IDE\..."
    // Isso significa que eles são relativos à pasta "bin" (onde está o .exe).
    // Logo, o diretório de trabalho base deve ser exeDir (bin), não exeDir\..
    std::string workDir = exeDir;

    std::string fullPython = workDir + "\\" + pythonPath;
    std::string fullScript = workDir + "\\" + entryMainScriptPython;

    // Normaliza caminhos (remove ..\) para o debug ficar legível e evitar problemas no CreateProcess
    char normPython[MAX_PATH] = {0};
    char normScript[MAX_PATH] = {0};
    GetFullPathNameA(fullPython.c_str(), MAX_PATH, normPython, NULL);
    GetFullPathNameA(fullScript.c_str(), MAX_PATH, normScript, NULL);

    std::string command = "\"" + std::string(normPython) + "\" \"" + std::string(normScript) + "\"";
    if (!folderArg.empty()) {
        command += " \"" + folderArg + "\"";
    }

    STARTUPINFOA si = { sizeof(si) };
    PROCESS_INFORMATION pi;

    si.dwFlags = STARTF_USESHOWWINDOW;
    si.wShowWindow = hideConsole ? SW_HIDE : SW_SHOW;

    DWORD creationFlags = hideConsole ? CREATE_NO_WINDOW : CREATE_NEW_CONSOLE;

    BOOL success = CreateProcessA(
        NULL,
        (LPSTR)command.c_str(),
        NULL,
        NULL,
        FALSE,
        creationFlags,
        NULL,
        workDir.c_str(),
        &si,
        &pi
    );

    if (success) {
        WaitForSingleObject(pi.hProcess, INFINITE);
        DWORD exitCode;
        GetExitCodeProcess(pi.hProcess, &exitCode);
        CloseHandle(pi.hProcess);
        CloseHandle(pi.hThread);
        return (exitCode == 0);
    } else {
        DWORD err = GetLastError();
        std::string errMsg = "CreateProcessA falhou!\nGetLastError() = " + std::to_string(err);
        MessageBoxA(NULL, errMsg.c_str(), "Erro CreateProcess", MB_OK | MB_ICONERROR);
    }

    return false;
}