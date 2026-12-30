@echo off
setlocal
pushd "%~dp0"
call "%~dp0scripts\resolve_python.bat"
if errorlevel 1 exit /b 1
%PYTHON_CMD% -B "%~dp0scripts\agent_cli.py" dashboard --port 0 --no-update-check
if errorlevel 1 pause
popd
