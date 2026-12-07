@echo off
REM ===========================================================================
REM Aperture Science - Plex Windows Migration Backup Tool
REM Run this on Windows BEFORE wiping the machine to install Debian.
REM It exports your Plex identity and databases to a single zip file.
REM ===========================================================================

echo.
echo ===========================================================================
echo  [Plex Windows Migration Export]
echo ===========================================================================
echo.

set OUTPUT_DIR=%USERPROFILE%\Desktop\Plex_Migration
if not exist "%OUTPUT_DIR%" mkdir "%OUTPUT_DIR%"

echo [1/3] Exporting Windows Registry (Plex Server Identity & Tokens)...
reg export "HKCU\Software\Plex, Inc.\Plex Media Server" "%OUTPUT_DIR%\plex_registry.reg" /y >nul
if %errorlevel% neq 0 (
    echo [WARNING] Could not export registry. Make sure Plex was run under this user account.
) else (
    echo [OK] Registry exported to %OUTPUT_DIR%\plex_registry.reg
)

echo [2/3] Copying Plex SQLite Databases (Watch history, libraries, posters)...
set PLEX_DATA=%LOCALAPPDATA%\Plex Media Server\Plug-in Support\Databases
if exist "%PLEX_DATA%" (
    copy "%PLEX_DATA%\com.plexapp.plugins.library*.db" "%OUTPUT_DIR%\" >nul 2>&1
    copy "%PLEX_DATA%\com.plexapp.plugins.library*.db-*" "%OUTPUT_DIR%\" >nul 2>&1
    echo [OK] Databases copied.
) else (
    echo [ERROR] Plex databases not found at %PLEX_DATA%
)

echo [3/3] Creating zip archive on your Desktop...
powershell -Command "Compress-Archive -Path '%OUTPUT_DIR%\*' -DestinationPath '%USERPROFILE%\Desktop\plex_backup.zip' -Force"

if exist "%USERPROFILE%\Desktop\plex_backup.zip" (
    echo.
    echo ===========================================================================
    echo  [SUCCESS] Backup created at:
    echo  %USERPROFILE%\Desktop\plex_backup.zip
    echo.
    echo  IMPORTANT: Copy 'plex_backup.zip' to your USB drive or Google Drive NOW!
    echo ===========================================================================
) else (
    echo [WARNING] Check %OUTPUT_DIR% for the exported files.
)

pause
