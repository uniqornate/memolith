@echo off
setlocal

rem Always run from the project root, even when launched by double-click.
cd /d "%~dp0"

title Memolith Dev

where npm.cmd >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Node.js and npm are required but npm was not found.
    echo Install Node.js, then run this file again.
    goto :failed
)

where cargo.exe >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Rust and Cargo are required but cargo was not found.
    echo Install Rust from https://rustup.rs/ then run this file again.
    goto :failed
)

where python.exe >nul 2>&1
if errorlevel 1 (
    echo [ERROR] Python is required but was not found.
    goto :failed
)

where uv.exe >nul 2>&1
if errorlevel 1 (
    echo [ERROR] uv is required to create Memolith's isolated runtime.
    echo Install uv from https://docs.astral.sh/uv/ then run this file again.
    goto :failed
)

echo [Memolith] Verifying isolated memory runtime...
python.exe "scripts\bootstrap_runtime.py"
if errorlevel 1 (
    echo [ERROR] Memolith runtime setup failed.
    goto :failed
)

if not exist "node_modules\.bin\tauri.cmd" (
    echo [Memolith] Installing Node.js dependencies...
    call npm.cmd install
    if errorlevel 1 (
        echo [ERROR] Dependency installation failed.
        goto :failed
    )
)

set "MEMOLITH_VITE_RUNNING="
powershell.exe -NoProfile -Command "$connection = @(Get-NetTCPConnection -LocalPort 2437 -State Listen -ErrorAction SilentlyContinue)[0]; if (-not $connection) { exit 0 }; $process = Get-CimInstance Win32_Process -Filter ('ProcessId = ' + $connection.OwningProcess); if ($process.CommandLine -like ('*' + (Get-Location).Path + '*vite*')) { exit 10 }; exit 11"
if errorlevel 11 (
    set "MEMOLITH_VITE_RUNNING=blocked"
) else if errorlevel 10 (
    set "MEMOLITH_VITE_RUNNING=yes"
)

if /i "%MEMOLITH_VITE_RUNNING%"=="blocked" (
    echo [ERROR] Port 2437 is already being used by another application.
    echo Close that application, then run this file again.
    goto :failed
)

echo [Memolith] Starting the server and desktop interface...
echo [Memolith] Close the application window or press Ctrl+C here to stop.
echo.

rem Tauri starts Vite through beforeDevCommand, opens the desktop window,
rem and the Rust application starts/stops the Python sidecar server.
if /i "%MEMOLITH_VITE_RUNNING%"=="yes" (
    echo [Memolith] Reusing the Vite server already running on port 2437.
    call cargo.exe run --manifest-path "src-tauri\Cargo.toml" --no-default-features
) else (
    call npm.cmd run tauri dev
)
if errorlevel 1 goto :failed

endlocal
exit /b 0

:failed
echo.
echo Memolith could not be started.
pause
endlocal
exit /b 1
