param([string]$internal)
$ErrorActionPreference="Stop"
Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class GamePy {
[DllImport("kernel32.dll",CharSet=CharSet.Unicode)] public static extern bool SetDllDirectory(string path);
[DllImport("python314.dll",CharSet=CharSet.Unicode,ExactSpelling=true)] public static extern void Py_SetPath(string path);
[DllImport("python314.dll")] public static extern void Py_Initialize();
[DllImport("python314.dll")] public static extern int PyRun_SimpleString(string code);
}
'@
[GamePy]::SetDllDirectory($internal)
[GamePy]::Py_SetPath("$internal\base_library.zip;$internal")
[GamePy]::Py_Initialize()
$status = [GamePy]::PyRun_SimpleString("exec(open('seat.py','rb').read())")
if ($status -ne 0) { exit 1 }
