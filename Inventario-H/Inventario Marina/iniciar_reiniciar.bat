@echo off
setlocal EnableExtensions

cd /d "%~dp0"

set "PORT=5000"
set "PYTHON_EXE="

if defined INVENTORY_PYTHON set "PYTHON_EXE=%INVENTORY_PYTHON%"
if not defined PYTHON_EXE if exist "%~dp0.venv\Scripts\python.exe" set "PYTHON_EXE=%~dp0.venv\Scripts\python.exe"
if not defined PYTHON_EXE if exist "%~dp0venv\Scripts\python.exe" set "PYTHON_EXE=%~dp0venv\Scripts\python.exe"
if not defined PYTHON_EXE if exist "%LocalAppData%\Programs\Python\Python314\python.exe" set "PYTHON_EXE=%LocalAppData%\Programs\Python\Python314\python.exe"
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

echo.
echo [1/3] Revisando el puerto %PORT%...

set "FOUND=0"
for /f "tokens=5" %%P in ('netstat -ano -p tcp ^| findstr ":%PORT% " ^| findstr /i "LISTENING"') do (
    set "FOUND=1"
    set "PID_TO_STOP=%%P"
    echo Deteniendo el proceso que escucha en el puerto %PORT% ^(PID %%P^)...
    taskkill /PID %%P /T >nul 2>&1
)

if "%FOUND%"=="1" (
    timeout /t 2 /nobreak >nul
    for /f "tokens=5" %%P in ('netstat -ano -p tcp ^| findstr ":%PORT% " ^| findstr /i "LISTENING"') do (
        echo El proceso PID %%P no finalizo limpiamente; cerrando forzadamente...
        taskkill /PID %%P /T /F >nul 2>&1
    )
    timeout /t 1 /nobreak >nul
)

echo.
echo [2/3] Direcciones IPv4 disponibles en esta computadora:
powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } | Sort-Object InterfaceMetric | Select-Object -ExpandProperty IPAddress"

echo.
echo [3/3] Iniciando Inventario Marina en 0.0.0.0:%PORT%...
echo Para abrir desde otros equipos use: http://DIRECCION_IPV4:%PORT%
echo Mantenga esta ventana abierta. Para detener el servidor, cierre esta ventana.
echo.

if "%PYTHON_EXE%"=="py -3" (
    py -3 app.py
) else if "%PYTHON_EXE%"=="python" (
    python app.py
) else (
    "%PYTHON_EXE%" app.py
)

if errorlevel 1 pause
endlocal
