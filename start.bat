@echo off
rem Starts the app at http://127.0.0.1:8765 and opens it in your browser.
rem   start.bat               photo sorter
rem   start.bat organizer     document organizer
rem   start.bat demo          fake camera roll, to see what it looks like
cd /d "%~dp0"
if "%PORT%"=="" set "PORT=8765"
set "URL=http://127.0.0.1:%PORT%/"
if /i "%1"=="organizer" set "URL=%URL%organizer.html"
if /i "%1"=="demo" set "URL=%URL%?demo"
curl -s -o nul "http://127.0.0.1:%PORT%/api/state" && (
  echo Already running.
  start "" "%URL%"
  exit /b 0
)
if not exist ".venv\Scripts\python.exe" call setup.bat
if not exist ".venv\Scripts\python.exe" exit /b 1
if /i "%1"=="demo" if not exist "dashboard\demo\mini\0.jpg" ".venv\Scripts\python.exe" scripts\demo.py
set "PYTHONUTF8=1"
start "" cmd /c "timeout /t 2 /nobreak >nul & start "" "%URL%""
".venv\Scripts\python.exe" scripts\server.py
