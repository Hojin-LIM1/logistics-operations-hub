@echo off
setlocal
cd /d "%~dp0"
call test.cmd
if errorlevel 1 exit /b 1
InboundReconcile.Tests.exe --pessimistic-test
exit /b %ERRORLEVEL%
