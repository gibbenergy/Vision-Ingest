@echo off
REM use_python.bat FOLDER : makes FOLDER a Python environment with exactly the version below, unless
REM it already is one. That Python is downloaded into .testenv the first time, inside this folder.
REM Your own Python, if you have one, isn't used or changed.

set "TOOLS=%~dp0..\.testenv"
set "PYTHON_VERSION=3.14.11"
set "PYTHON_NAME=python-%PYTHON_VERSION%-amd64"
set "PYTHON_URL=https://www.python.org/ftp/python/%PYTHON_VERSION%/%PYTHON_NAME%.zip"
set "PYTHON_SHA256=3cc72b5a42e613a1927f9fcf8c595760164fb488ec86db37bda4d6c6f0e75d6e"

if exist "%TOOLS%\%PYTHON_NAME%\python.exe" goto ENVIRONMENT
if not exist "%TOOLS%" mkdir "%TOOLS%"
"%SystemRoot%\System32\curl.exe" --fail --silent --show-error --location --output "%TOOLS%\python.zip" "%PYTHON_URL%"
if errorlevel 1 exit /b 1
"%SystemRoot%\System32\certutil.exe" -hashfile "%TOOLS%\python.zip" SHA256 | "%SystemRoot%\System32\findstr.exe" /i /x "%PYTHON_SHA256%" >nul
if errorlevel 1 (
    echo [ERROR] The Python download isn't the expected file, so it wasn't used.
    exit /b 1
)
REM Unpacked under another name first, so half of it is never used
if exist "%TOOLS%\python.part" rmdir /s /q "%TOOLS%\python.part"
mkdir "%TOOLS%\python.part"
"%SystemRoot%\System32\tar.exe" -xf "%TOOLS%\python.zip" -C "%TOOLS%\python.part"
if errorlevel 1 exit /b 1
move "%TOOLS%\python.part" "%TOOLS%\%PYTHON_NAME%" >nul
if errorlevel 1 exit /b 1
del "%TOOLS%\python.zip"

:ENVIRONMENT
"%SystemRoot%\System32\findstr.exe" /x /c:"version = %PYTHON_VERSION%" "%~1\pyvenv.cfg" >nul 2>nul
if errorlevel 1 goto NEW_ENVIRONMENT
call :CHECK "%~1"
if not errorlevel 1 exit /b 0
REM The project folder was moved, or this was interrupted. Correct that, and keep the packages
"%TOOLS%\%PYTHON_NAME%\python.exe" -m venv --upgrade "%~1"
call :CHECK "%~1"
if not errorlevel 1 exit /b 0

:NEW_ENVIRONMENT
"%TOOLS%\%PYTHON_NAME%\python.exe" -m venv --clear "%~1"
exit /b %ERRORLEVEL%

:CHECK
REM pip.exe is made last, so without it the environment is only half finished
if not exist "%~1\Scripts\pip.exe" exit /b 1
"%~1\Scripts\python.exe" -c "import pip" >nul 2>nul
exit /b %ERRORLEVEL%
