@echo off
rem One-time setup for Windows: checks Python, installs the packages into .venv\
cd /d "%~dp0"
set "PYCMD="
where python >nul 2>nul && set "PYCMD=python"
if not defined PYCMD where py >nul 2>nul && set "PYCMD=py -3"
if not defined PYCMD (
  echo Python 3 was not found. Install it from https://www.python.org/downloads/
  echo and tick "Add python.exe to PATH" during setup, then run setup.bat again.
  pause
  exit /b 1
)
where ffmpeg >nul 2>nul || echo Note: ffmpeg is not installed, so videos get grey previews. Install with: winget install ffmpeg
where tesseract >nul 2>nul || if not exist "C:\Program Files\Tesseract-OCR\tesseract.exe" (
  echo Note: Tesseract OCR is not installed, so scanned PDFs and images cannot be read.
  echo       Install with: winget install UB-Mannheim.TesseractOCR
)
%PYCMD% -m venv .venv || (echo Could not create the virtual environment. & pause & exit /b 1)
".venv\Scripts\python.exe" -m pip install -q --upgrade pip
".venv\Scripts\python.exe" -m pip install -q -r requirements.txt || (echo Package install failed. Check your internet connection. & pause & exit /b 1)
echo.
echo Setup done. Next: double-click start.bat
pause
