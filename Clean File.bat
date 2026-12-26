@echo off
rem Double-click to choose a file, or drag Excel/CSV files onto this icon.
rem The first run creates a private Python environment in .venv; later runs start straight away.
setlocal
set "APP=%~dp0"
set "PY=%APP%.venv\Scripts\python.exe"
if exist "%APP%.venv\ready.txt" goto run

echo First run: setting up. This can take a few minutes...
if exist "%PY%" goto packages
py -3.13 -m venv "%APP%.venv" 2>nul
if not exist "%PY%" python -m venv "%APP%.venv"
if not exist "%PY%" goto nopython
:packages
"%PY%" -m pip install --disable-pip-version-check -q -r "%APP%requirements-cli.txt"
if errorlevel 1 goto failed
echo ok> "%APP%.venv\ready.txt"

:run
"%PY%" "%APP%clean.py" %*
echo.
pause
exit /b

:nopython
echo Python was not found. Install Python 3.12 or newer from python.org, then try again.
pause
exit /b 1

:failed
echo The setup did not finish. Check your internet connection and try again.
pause
exit /b 1
