@echo off
if defined RESOLVE_CUT_PYTHON goto configured
if exist "%~dp0.venv\Scripts\python.exe" goto venv
if exist "%~dp0dist\ResolveCut8\ResolveCutCLI.exe" goto packaged8
if exist "%~dp0dist\ResolveCut\ResolveCutCLI.exe" goto packaged
set "TASK_PYTHON=python"
goto source
:configured
set "TASK_PYTHON=%RESOLVE_CUT_PYTHON%"
goto source
:venv
set "TASK_PYTHON=%~dp0.venv\Scripts\python.exe"
:source
pushd "%~dp0"
"%TASK_PYTHON%" -X utf8 -m resolve_cut_tool %*
set "TASK_EXIT=%ERRORLEVEL%"
popd
exit /b %TASK_EXIT%
:packaged
"%~dp0dist\ResolveCut\ResolveCutCLI.exe" %*
exit /b %ERRORLEVEL%
:packaged8
"%~dp0dist\ResolveCut8\ResolveCutCLI.exe" %*
exit /b %ERRORLEVEL%
