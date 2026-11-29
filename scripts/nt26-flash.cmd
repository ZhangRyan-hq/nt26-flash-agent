@echo off
setlocal
set "NT26_PYTHON=%~dp0..\.venv\Scripts\python.exe"
if exist "%NT26_PYTHON%" goto run_venv
where py >nul 2>nul
if not errorlevel 1 goto run_py
where python >nul 2>nul
if not errorlevel 1 goto run_python
echo Python 3.10+ is required. Install Python and the dependencies in README.md. 1>&2
exit /b 9009

:run_venv
"%NT26_PYTHON%" "%~dp0nt26-flash" %*
exit /b %errorlevel%

:run_py
py -3 "%~dp0nt26-flash" %*
exit /b %errorlevel%

:run_python
python "%~dp0nt26-flash" %*
exit /b %errorlevel%
