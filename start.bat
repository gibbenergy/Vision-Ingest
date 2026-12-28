@echo off
REM Installs whatever is still missing, and then starts VisionIngest. The first time downloads
REM about 5 GB. Everything goes into this folder. If it was interrupted, just run it again.
REM "start.bat setup" stops after the setup.

setlocal
cd /d "%~dp0"

set "PYTHON=%CD%\env\Scripts\python.exe"
REM Keep downloads in this folder as well
set "PIP_CACHE_DIR=%CD%\env\cache\pip"

echo.
echo ================================================
echo VisionIngest - Document Extraction with GLM-OCR + LLM
echo ================================================
echo.
if /i "%~1"=="setup" goto CHECK_PACKAGES
if exist "%PYTHON%" "%PYTHON%" backend\wait_until_closed.py 2>nul
echo Press Ctrl+C to exit, or any other key to continue...
pause >nul

:CHECK_PACKAGES
echo [1/4] Preparing Python...
call tools\use_python.bat env
if errorlevel 1 goto FAILED

REM installed.txt is a copy of requirements.lock, made after everything in it was installed
"%SystemRoot%\System32\fc.exe" /b requirements.lock env\installed.txt >nul 2>nul
if not errorlevel 1 goto CHECK_GPU
echo [2/4] Installing the Python packages. The first time downloads about 2 GB...
REM Exactly the versions in the list, and nothing that isn't in it. "pip check" sees if one is missing
"%PYTHON%" -m pip install --disable-pip-version-check --no-deps -r requirements.lock
if errorlevel 1 goto FAILED
"%PYTHON%" -m pip check
if errorlevel 1 goto FAILED
copy /y requirements.lock env\installed.txt >nul
if exist "%PIP_CACHE_DIR%" rmdir /s /q "%PIP_CACHE_DIR%"

:CHECK_GPU
"%PYTHON%" -c "import sys, torch; found = torch.cuda.is_available(); print('Graphics card:', torch.cuda.get_device_name(0) if found else 'none found'); sys.exit(0 if found else 2)"
if errorlevel 2 (
    echo [ERROR] VisionIngest needs an NVIDIA graphics card with an up-to-date driver.
    goto FAILED
)
if errorlevel 1 goto FAILED

echo [3/4] Checking the OCR model. The first time downloads about 3 GB...
"%PYTHON%" backend\get_model.py
if errorlevel 1 goto FAILED

echo [4/4] Checking the packages for the screen...
call tools\use_node.bat
if errorlevel 1 goto FAILED
cd frontend
call npm install --no-audit --no-fund --loglevel=error
if errorlevel 1 goto FAILED
cd ..

echo.
echo Setup is complete.
REM Ask Ollama the same way the app does. The app starts without it too, so this is only a warning
"%PYTHON%" -c "import ollama; ollama.Client(timeout=5).list()" >nul 2>nul
if errorlevel 1 (
    echo.
    echo [WARNING] Ollama isn't running, and the app needs it to fill in the fields.
    echo Open Ollama from the Start menu. If it isn't installed yet: winget install Ollama.Ollama
)
if /i "%~1"=="setup" exit /b 0

start "VisionIngest - Backend" /d "%CD%\backend" cmd /k ""%PYTHON%" run.py"
REM The screen opens the browser itself, on the port from ports.json. "npm run dev" would rename the window
start "VisionIngest - Frontend" /d "%CD%\frontend" cmd /k "node node_modules\vite\bin\vite.js --open"

echo.
echo VisionIngest is starting in two new windows, and the browser opens by itself.
echo The OCR model needs a moment to load. To stop the app, close those two windows.
echo.
echo Press any key to close this window...
pause >nul
exit /b 0

:FAILED
echo.
echo [ERROR] The setup isn't complete, so VisionIngest wasn't started. The reason is shown above.
echo Run start.bat again to continue. What was already installed is kept.
echo.
pause
exit /b 1
