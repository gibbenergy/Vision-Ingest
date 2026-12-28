@echo off
REM Makes Node.js available to the script that calls this. The first time it's downloaded into
REM .testenv, inside this folder. Your own Node.js, if you have one, isn't used or changed.

set "TOOLS=%~dp0..\.testenv"
set "NODE_NAME=node-v24.24.0-win-x64"
set "NODE_URL=https://nodejs.org/dist/v24.24.0/%NODE_NAME%.zip"
set "NODE_SHA256=97cde0e6f2bfc44422cdb37ea507ca06f257b8bd70852ee532d44684e46561fc"

set "npm_config_cache=%TOOLS%\npm-cache"
set "npm_config_update_notifier=false"

if exist "%TOOLS%\%NODE_NAME%\node.exe" goto READY
if not exist "%TOOLS%" mkdir "%TOOLS%"
"%SystemRoot%\System32\curl.exe" --fail --silent --show-error --location --output "%TOOLS%\node.zip" "%NODE_URL%"
if errorlevel 1 exit /b 1
"%SystemRoot%\System32\certutil.exe" -hashfile "%TOOLS%\node.zip" SHA256 | "%SystemRoot%\System32\findstr.exe" /i /x "%NODE_SHA256%" >nul
if errorlevel 1 (
    echo [ERROR] The Node.js download isn't the expected file, so it wasn't used.
    exit /b 1
)
"%SystemRoot%\System32\tar.exe" -xf "%TOOLS%\node.zip" -C "%TOOLS%"
if errorlevel 1 exit /b 1
del "%TOOLS%\node.zip"

:READY
set "PATH=%TOOLS%\%NODE_NAME%;%PATH%"
exit /b 0
