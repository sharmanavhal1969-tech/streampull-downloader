@echo off
cd /d "%~dp0"
set "PY_CMD=python"
where python >nul 2>nul
if errorlevel 1 (
  if exist "C:\Users\LENOVO\AppData\Local\Programs\Python\Python314\python.exe" (
    set "PY_CMD=C:\Users\LENOVO\AppData\Local\Programs\Python\Python314\python.exe"
  )
)
echo Starting StreamPull at http://127.0.0.1:8765 ...
"%PY_CMD%" server.py
if errorlevel 1 (
  echo.
  echo Server exited with an error. Press any key to close.
  pause >nul
)
