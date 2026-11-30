@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo muesli isn't installed here yet. Run "uv sync" here with uv.exe from
  echo   %APPDATA%\Python\Python312\Scripts\uv.exe  or  %USERPROFILE%\.local\bin\uv.exe
  pause
  exit /b 1
)
".venv\Scripts\python.exe" -m muesli_win %*
if errorlevel 1 pause
