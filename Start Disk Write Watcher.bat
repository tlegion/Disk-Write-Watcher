@echo off
rem Double-click this file in Windows Explorer to start the Disk Write Watcher GUI.

setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" (
    set "PYTHON=.venv\Scripts\python.exe"
) else (
    where py >nul 2>nul
    if errorlevel 1 (
        echo Python 3.11 or newer is required, but the Python launcher was not found.
        echo Install Python from https://www.python.org/downloads/windows/ and try again.
        pause
        exit /b 1
    )

    echo Preparing the project's Python environment...
    py -3 -m venv .venv
    if errorlevel 1 (
        echo Could not create .venv. Python 3.11 or newer is required.
        pause
        exit /b 1
    )
    set "PYTHON=.venv\Scripts\python.exe"
)

"%PYTHON%" -c "import process_disk_write_watcher" >nul 2>nul
if errorlevel 1 (
    echo Installing the project into .venv, including its Windows psutil dependency...
    "%PYTHON%" -m pip install -e .
    if errorlevel 1 (
        echo Installation failed. Check your network connection and Python version.
        pause
        exit /b 1
    )
)

"%PYTHON%" -m process_disk_write_watcher.gui --root .
if errorlevel 1 pause
