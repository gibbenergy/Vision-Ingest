@echo off
REM Runs all tests. They use made-up documents, and stand-ins for the OCR model,
REM the graphics card and Ollama, so none of those have to be installed or running.
REM
REM The first run needs the internet, to download the test tools into .testenv and
REM frontend\node_modules. Nothing is installed outside this folder.

setlocal
cd /d "%~dp0"

set "TOOLS=%CD%\.testenv"
set "PYTHON=%TOOLS%\python\Scripts\python.exe"

REM Keep downloads and temporary files inside the project as well
set "PIP_CACHE_DIR=%TOOLS%\pip-cache"
set "TEMP=%TOOLS%\tmp"
set "TMP=%TOOLS%\tmp"
if not exist "%TEMP%" mkdir "%TEMP%"

echo Preparing the test tools. The first time takes a few minutes...

call tools\use_python.bat "%TOOLS%\python"
if errorlevel 1 goto SETUP_FAILED
REM With the same versions as the app, also for the packages that these packages need
"%PYTHON%" -m pip install --quiet --disable-pip-version-check -r backend\tests\requirements.txt -c requirements.lock
if errorlevel 1 goto SETUP_FAILED

call tools\use_node.bat
if errorlevel 1 goto SETUP_FAILED
cd frontend
call npm install --no-audit --no-fund --loglevel=error
if errorlevel 1 goto SETUP_FAILED
cd ..

echo.
echo ================ Server tests ================
"%PYTHON%" -m pytest -p no:cacheprovider backend\tests
set "SERVER_RESULT=%ERRORLEVEL%"

echo.
echo ================ Screen tests ================
cd frontend
call npm test
set "SCREEN_RESULT=%ERRORLEVEL%"
cd ..

echo.
if "%SERVER_RESULT%%SCREEN_RESULT%"=="00" (
    echo ALL TESTS ARE GOOD.
    set "RESULT=0"
) else (
    echo SOMETHING IS WRONG. Look for FAILED or FAIL above.
    set "RESULT=1"
)
echo.
pause
exit /b %RESULT%

:SETUP_FAILED
echo.
echo [ERROR] The test tools couldn't be prepared, so no tests were run.
echo.
pause
exit /b 1
