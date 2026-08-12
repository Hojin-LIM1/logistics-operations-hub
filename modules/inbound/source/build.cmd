@echo off
setlocal
cd /d "%~dp0"
set "CSC=%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
if not exist "%CSC%" set "CSC=%WINDIR%\Microsoft.NET\Framework\v4.0.30319\csc.exe"
if not exist "%CSC%" (
  echo .NET Framework C# compiler was not found.
  pause
  exit /b 1
)

"%CSC%" /nologo /warn:4 /optimize+ /platform:anycpu /target:winexe ^
  /out:"PMS-EzAdmin_InboundReconcile.exe" ^
  /reference:System.Windows.Forms.dll ^
  /reference:System.Drawing.dll ^
  /reference:System.Core.dll ^
  /reference:System.Web.Extensions.dll ^
  /reference:Microsoft.CSharp.dll ^
  AssemblyInfo.cs Models.cs ReconcileCore.cs ExcelData.cs ExcelExporter.cs RunHistory.cs MainForm.cs TestSuite.cs PessimisticTestSuite.cs Program.cs

if errorlevel 1 (
  echo Build failed.
  pause
  exit /b 1
)

echo Build complete: PMS-EzAdmin_InboundReconcile.exe
pause
