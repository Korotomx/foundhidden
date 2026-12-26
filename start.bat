@echo off
setlocal EnableExtensions
pushd "%~dp0" >nul 2>nul
if errorlevel 1 (
  echo error: could not enter the FoundHidden folder.
  pause
  exit /b 1
)

set "UV="
for /f "delims=" %%I in ('where uv 2^>nul') do set "UV=%%I"
if not defined UV if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV=%USERPROFILE%\.local\bin\uv.exe"
if not defined UV if exist "%USERPROFILE%\.cargo\bin\uv.exe" set "UV=%USERPROFILE%\.cargo\bin\uv.exe"
if defined UV goto run

echo Setting up uv ^(first run only^)...
powershell -NoProfile -ExecutionPolicy Bypass -Command "irm https://astral.sh/uv/install.ps1 | iex"
if errorlevel 1 goto uv_failed
set "PATH=%USERPROFILE%\.local\bin;%USERPROFILE%\.cargo\bin;%PATH%"

set "UV="
for /f "delims=" %%I in ('where uv 2^>nul') do set "UV=%%I"
if not defined UV if exist "%USERPROFILE%\.local\bin\uv.exe" set "UV=%USERPROFILE%\.local\bin\uv.exe"
if not defined UV if exist "%USERPROFILE%\.cargo\bin\uv.exe" set "UV=%USERPROFILE%\.cargo\bin\uv.exe"
if not defined UV goto uv_failed

:run
"%UV%" run --isolated --extra web --extra ffmpeg python -m allrgb.web --open %*
set "RC=%ERRORLEVEL%"
popd >nul 2>nul
if not "%RC%"=="0" call :run_failed
exit /b %RC%

:run_failed
echo error: FoundHidden failed to start. Check network access and the output above, then rerun this file.
call :maybe_pause
exit /b 0

:uv_failed
echo error: uv installation failed. Install uv from https://docs.astral.sh/uv/ and run this file again.
popd >nul 2>nul
call :maybe_pause
exit /b 1

:maybe_pause
echo "%CMDCMDLINE%" | findstr /i /c:"/c" >nul
if not errorlevel 1 pause
exit /b 0
