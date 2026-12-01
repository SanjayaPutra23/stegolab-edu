@echo off
setlocal EnableExtensions
cd /d "%~dp0"

title StegoLab Edu — Server Lokal

set "PYTHON_EXE="

:: 1. Cari Python: .venv -> venv -> PATH (python) -> py -3
if exist ".venv\Scripts\python.exe" (
    set "PYTHON_EXE=.venv\Scripts\python.exe"
) else if exist "venv\Scripts\python.exe" (
    set "PYTHON_EXE=venv\Scripts\python.exe"
) else (
    for /f "delims=" %%i in ('where python 2^>nul') do (
        if not defined PYTHON_EXE set "PYTHON_EXE=%%i"
    )
)

if not defined PYTHON_EXE (
    for /f "delims=" %%i in ('py -3 -c "import sys; print(sys.executable)" 2^>nul') do (
        if not defined PYTHON_EXE set "PYTHON_EXE=%%i"
    )
)

if not defined PYTHON_EXE (
    echo.
    echo [GALAT] Python 3.10+ tidak ditemukan di komputer ini.
    echo Silakan instal Python 3.10+ dari https://www.python.org/downloads/
    echo dan pastikan opsi "Add Python to PATH" dicentang saat instalasi.
    echo.
    pause
    exit /b 1
)

:: 2. Periksa apakah Flask sudah terpasang
"%PYTHON_EXE%" -c "import flask" >nul 2>&1
if errorlevel 1 (
    echo [INFO] Paket Flask belum terpasang. Memasang dependensi dari requirements.txt...
    "%PYTHON_EXE%" -m pip install -r requirements.txt
    if errorlevel 1 (
        echo.
        echo [GALAT] Gagal memasang dependensi Python. Periksa koneksi internet Anda.
        echo.
        pause
        exit /b 1
    )
)

:: 3. Tampilkan banner startup
echo.
echo ============================================================================
echo   StegoLab Edu — Laboratorium Kriptografi ^& Steganography
echo   Python : %PYTHON_EXE%
echo   Alamat : http://127.0.0.1:5000
echo.
echo   Peramban akan dibuka otomatis dalam 2 detik...
echo   Tekan Ctrl+C untuk menghentikan server.
echo ============================================================================
echo.

:: 4. Buka browser default setelah jeda 2 detik di latar belakang
start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:5000"

:: 5. Jalankan aplikasi Flask
"%PYTHON_EXE%" app.py
if errorlevel 1 (
    echo.
    echo [GALAT] Server StegoLab Edu berhenti dengan kode kesalahan (%ERRORLEVEL%).
    echo.
    pause
    exit /b %ERRORLEVEL%
)

endlocal
