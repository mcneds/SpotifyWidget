@echo off
setlocal
cd /d "%~dp0"
title SpotifyWidget Setup

echo.
echo ========================================
echo          SpotifyWidget Setup
echo ========================================
echo.

if not exist "requirements.txt" (
    echo ERROR: requirements.txt was not found beside setup.bat.
    goto :fail
)

rem Find a usable Python installation only if the virtual environment
rem does not already exist.
if not exist "MediaWidget\Scripts\python.exe" (
    echo [1/3] Creating Python environment...
    set "VENV_CREATED="

    where py.exe >nul 2>&1
    if not errorlevel 1 (
        py -3 -m venv MediaWidget
        if not errorlevel 1 set "VENV_CREATED=1"
    )

    if not defined VENV_CREATED (
        where python.exe >nul 2>&1
        if errorlevel 1 goto :python_missing

        python -m venv MediaWidget
        if errorlevel 1 goto :python_fail
    )
) else (
    echo [1/3] Existing Python environment found.
)

echo [2/3] Installing/updating dependencies...
"MediaWidget\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto :pip_fail

"MediaWidget\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :pip_fail

echo [3/3] Creating the local shortcut...
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0create_shortcut.ps1"
if errorlevel 1 (
    echo Could not create MediaWidget.lnk. You can still use MediaWidget.bat.
    pause
)

echo Opening SpotifyWidget...
call "%~dp0MediaWidget.bat"
exit /b %errorlevel%

:python_missing
echo.
echo ERROR: Python 3 was not found.
echo Install Python 3, make sure the Python launcher or python.exe is
echo available, then run setup.bat again.
goto :fail

:python_fail
echo.
echo ERROR: Could not create the MediaWidget Python environment.
goto :fail

:pip_fail
echo.
echo ERROR: Dependency installation failed.
echo Check the output above for the package or network error.
goto :fail

:fail
echo.
echo Setup did not complete.
echo.
pause
exit /b 1
