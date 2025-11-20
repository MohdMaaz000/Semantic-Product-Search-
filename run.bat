@echo off
setlocal enabledelayedexpansion

set ROOT=%~dp0
set VENV=%ROOT%\.venv
set PYTHON=%VENV%\Scripts\python.exe
set CONFIG=%1
if "%CONFIG%"=="" set CONFIG=config.yaml

if not exist "%VENV%" (
    echo Creating virtual environment at "%VENV%"
    python -m venv "%VENV%"
)

if not exist "%PYTHON%" (
    echo Python executable not found in virtual environment: "%PYTHON%"
    exit /b 1
)

echo Upgrading pip
"%PYTHON%" -m pip install --upgrade pip >nul

echo Installing dependencies from requirements.txt
"%PYTHON%" -m pip install -r "%ROOT%requirements.txt"

echo Launching Streamlit app
"%PYTHON%" "%ROOT%manage.py" launch --config "%CONFIG%"

endlocal
