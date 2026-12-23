@echo off
setlocal EnableExtensions

cd /d "%~dp0"

set "DB_PATH=%~dp0inventario.db"
set "RETENTION_DAYS=30"

if not "%~1"=="" (
    set "BACKUP_DIR=%~1"
) else if defined INVENTORY_BACKUP_DIR (
    set "BACKUP_DIR=%INVENTORY_BACKUP_DIR%"
) else (
    set "BACKUP_DIR=%~dp0backups"
)

set "PYTHON_EXE="
if defined INVENTORY_PYTHON set "PYTHON_EXE=%INVENTORY_PYTHON%"
if not defined PYTHON_EXE if exist "%~dp0.venv\Scripts\python.exe" set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if not defined PYTHON_EXE if exist "%~dp0venv\Scripts\python.exe" set "PYTHON_EXE=%~dp0venv\Scripts\python.exe"
if not defined PYTHON_EXE if exist "%LocalAppData%\Python\pythoncore-3.14-64\python.exe" set "PYTHON_EXE=%LocalAppData%\Python\pythoncore-3.14-64\python.exe"
if not defined PYTHON_EXE (
    where py >nul 2>&1
    if not errorlevel 1 set "PYTHON_EXE=py -3"
)
if not defined PYTHON_EXE (
    where python >nul 2>&1
    if not errorlevel 1 set "PYTHON_EXE=python"
)
if not defined PYTHON_EXE (
    echo No se encontro Python. Instale Python o configure INVENTORY_PYTHON.
    pause
    exit /b 1
)

if "%PYTHON_EXE%"=="py -3" (
    py -3 "%~dp0respaldar_bd.py" "%DB_PATH%" "%BACKUP_DIR%" "%RETENTION_DAYS%"
) else if "%PYTHON_EXE%"=="python" (
    python "%~dp0respaldar_bd.py" "%DB_PATH%" "%BACKUP_DIR%" "%RETENTION_DAYS%"
) else (
    "%PYTHON_EXE%" "%~dp0respaldar_bd.py" "%DB_PATH%" "%BACKUP_DIR%" "%RETENTION_DAYS%"
)

if errorlevel 1 (
    echo El respaldo no pudo completarse.
    pause
    exit /b 1
)

echo.
echo Respaldo completado.
pause
endlocal
