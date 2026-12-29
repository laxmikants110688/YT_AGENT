@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo ERROR: Project virtual environment not found.
    pause
    exit /b 1
)
set "NPM_CMD="
for %%I in (npm.cmd) do if exist "%%~$PATH:I" set "NPM_CMD=%%~$PATH:I"
if not defined NPM_CMD if exist "%ProgramFiles%\nodejs\npm.cmd" set "NPM_CMD=%ProgramFiles%\nodejs\npm.cmd"
if not defined NPM_CMD (
    echo ERROR: Node.js and npm are required for the upgraded React Studio.
    echo Install Node.js from https://nodejs.org/ and restart VS Code.
    pause
    exit /b 1
)
set "PATH=C:\Program Files\nodejs;%PATH%"
if not exist "web-client\node_modules" (
    echo Installing Studio frontend dependencies...
    pushd web-client
    call "%NPM_CMD%" ci
    if errorlevel 1 (
        popd
        echo ERROR: Frontend dependency installation failed.
        pause
        exit /b 1
    )
    popd
)
echo Building React Studio...
pushd web-client
call "%NPM_CMD%" run build
if errorlevel 1 (
    popd
    echo ERROR: React Studio build failed.
    pause
    exit /b 1
)
popd
".venv\Scripts\python.exe" -u web_app.py --open
pause
