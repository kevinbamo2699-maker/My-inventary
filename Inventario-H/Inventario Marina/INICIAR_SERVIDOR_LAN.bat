@echo off
cd /d "%~dp0"
"C:\Users\soporte.pv\AppData\Local\Python\pythoncore-3.14-64\python.exe" app.py
if errorlevel 1 pause
