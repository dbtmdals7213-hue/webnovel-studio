@echo off
setlocal
rem Set these two values if your files are in a different location.
set "DISTRO=Ubuntu"
set "STUDIO_DIR=%~dp0."

if not exist "%STUDIO_DIR%\studio\dashboard.py" (
    echo Cannot find studio\dashboard.py. Put this launcher beside the studio folder.
    pause
    exit /b 1
)
if /i "%~1"=="--check" goto check
echo Open http://127.0.0.1:8765/ after the server starts.
echo Press Ctrl+C in this window to stop it.
if /i "%~1"=="--offline" (
    wsl.exe -d %DISTRO% --cd "%STUDIO_DIR%" --exec env -u AI_STUDIO_DB -u AI_STUDIO_ENABLE_WEB_LIVE python3 -B -m studio.dashboard
) else (
    wsl.exe -d %DISTRO% --cd "%STUDIO_DIR%" --exec env -u AI_STUDIO_DB AI_STUDIO_ENABLE_WEB_LIVE=YES_I_APPROVE_MODEL_USAGE python3 -B -m studio.dashboard
)
set "RESULT=%ERRORLEVEL%"
if not "%RESULT%"=="0" pause
exit /b %RESULT%

:check
wsl.exe -d %DISTRO% --cd "%STUDIO_DIR%" --exec python3 -B -c "import studio.dashboard; print('Studio import OK')"
exit /b %ERRORLEVEL%
