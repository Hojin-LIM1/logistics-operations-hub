@echo off
setlocal
cd /d "%~dp0"
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%CSC%" (
  echo .NET Framework C# compiler was not found.
  exit /b 1
)

"%CSC%" /nologo /codepage:65001 /warn:4 /optimize+ /platform:anycpu /target:winexe /out:"..\LogisticsUnifiedApp.exe" /reference:System.dll /reference:System.Core.dll /reference:System.Drawing.dll /reference:System.Windows.Forms.dll /reference:System.Web.Extensions.dll /reference:System.Net.Http.dll RunHistory.cs UnifiedLauncher.cs

if errorlevel 1 exit /b 1
echo Build complete: ..\LogisticsUnifiedApp.exe
exit /b 0
