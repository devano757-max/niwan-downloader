@echo off
setlocal
cd /d "%~dp0"
title NIWAN DOWNLOADER v0.7

echo ==========================================
echo       NIWAN DOWNLOADER v0.7
echo ==========================================
echo.

where py >nul 2>nul
if errorlevel 1 (
  echo Python Launcher tidak ditemukan.
  echo Install Python 3.10 atau lebih baru.
  pause
  exit /b 1
)

py -3 -c "import sys; raise SystemExit(0 if sys.version_info >= (3,10) else 1)"
if errorlevel 1 (
  echo Python 3.10 atau lebih baru diperlukan.
  pause
  exit /b 1
)

set "VENV_PY=%~dp0.venv\Scripts\python.exe"

if not exist "%VENV_PY%" (
  echo Membuat lingkungan Python NIWAN...
  py -3 -m venv "%~dp0.venv"
  if errorlevel 1 (
    echo Gagal membuat lingkungan Python.
    pause
    exit /b 1
  )
)

"%VENV_PY%" -c "import yt_dlp, PIL, gallery_dl, requests, urllib3" >nul 2>nul
if errorlevel 1 (
  echo Memasang dependensi NIWAN Downloader...
  "%VENV_PY%" -m pip install --disable-pip-version-check -r "%~dp0requirements.txt"
  if errorlevel 1 (
    echo Gagal memasang dependensi. Periksa koneksi internet.
    pause
    exit /b 1
  )
)

where ffmpeg >nul 2>nul
if errorlevel 1 echo PERINGATAN: FFmpeg tidak ditemukan. Konversi MP4 tertentu tidak tersedia.

where ffprobe >nul 2>nul
if errorlevel 1 echo PERINGATAN: FFprobe tidak ditemukan. Pemeriksaan media tidak tersedia.

set "HOST=127.0.0.1"
set "PORT=8765"

start "" http://127.0.0.1:8765
"%VENV_PY%" server.py

if errorlevel 1 (
  echo.
  echo Server gagal dijalankan. Periksa pesan error di atas.
  pause
)

endlocal
