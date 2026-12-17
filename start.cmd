@echo off
setlocal
cd /d "%~dp0"

set "FRAMZIA_PYTHON=python"
if exist "%~dp0.venv\Scripts\python.exe" (
    set "FRAMZIA_PYTHON=%~dp0.venv\Scripts\python.exe"
) else (
    where python >nul 2>&1
    if errorlevel 1 (
        echo Python was not found. Install Python 3.12 or create the Framzia .venv.
        if "%~1"=="" pause
        exit /b 1
    )
)

"%FRAMZIA_PYTHON%" -X utf8 "%~dp0tools\launch.py" %*
set "FRAMZIA_EXITCODE=%ERRORLEVEL%"
if not "%FRAMZIA_EXITCODE%"=="0" if "%~1"=="" pause
endlocal & exit /b %FRAMZIA_EXITCODE%
