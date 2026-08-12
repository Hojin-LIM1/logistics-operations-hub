@echo off
setlocal
cd /d "%~dp0"
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%CSC%" (
  echo .NET Framework C# compiler was not found.
  exit /b 1
)

"%CSC%" /nologo /warn:4 /target:exe ^
  /out:"InboundReconcile.Tests.exe" ^
  /reference:System.Windows.Forms.dll ^
  /reference:System.Drawing.dll ^
  /reference:System.Core.dll ^
  /reference:System.Web.Extensions.dll ^
  /reference:Microsoft.CSharp.dll ^
  AssemblyInfo.cs Models.cs ReconcileCore.cs ExcelData.cs ExcelExporter.cs RunHistory.cs MainForm.cs TestSuite.cs PessimisticTestSuite.cs Program.cs
if errorlevel 1 exit /b 1

InboundReconcile.Tests.exe --self-test
if errorlevel 1 exit /b 1
InboundReconcile.Tests.exe --ui-smoke
if errorlevel 1 exit /b 1
InboundReconcile.Tests.exe --stress-test
if errorlevel 1 exit /b 1

if "%~1"=="" exit /b 0
if "%~2"=="" (
  echo Excel smoke test requires: test.cmd folder yyyy-MM-dd yyyy-MM-dd
  exit /b 1
)
if "%~3"=="" (
  echo Excel smoke test requires: test.cmd folder yyyy-MM-dd yyyy-MM-dd
  exit /b 1
)
InboundReconcile.Tests.exe --excel-smoke "%~1" "%~2" "%~3"
exit /b %ERRORLEVEL%
