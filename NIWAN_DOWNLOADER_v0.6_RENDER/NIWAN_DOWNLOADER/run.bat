@echo off
cd /d "%~dp0"
title NIWAN DOWNLOADER v0.7
echo ==========================================
echo       NIWAN DOWNLOADER v0.7
echo ==========================================
echo.
set "HOST=127.0.0.1"
set "PORT=8765"
where py >nul 2>nul
if errorlevel 1 (
  echo Python Launcher tidak ditemukan.
  echo Install Python 3.10 atau lebih baru, lalu coba lagi.
  pause
  exit /b 1
)
start "" http://127.0.0.1:8765
py -3 server.py
if errorlevel 1 (
  echo.
  echo Server gagal dijalankan. Periksa pesan error di atas.
  pause
)
