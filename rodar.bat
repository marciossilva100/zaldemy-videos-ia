@echo off
rem Roda o sistema e grava o log em logs\AAAA-MM-DD.log. Repassa argumentos para o main.py.
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

if not exist "logs" mkdir logs
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM-dd"') do set "HOJE=%%i"

call ".venv\Scripts\activate.bat"
python main.py %* >> "logs\%HOJE%.log" 2>&1
set "CODIGO=%ERRORLEVEL%"
echo Saida: %CODIGO% (log em logs\%HOJE%.log)
exit /b %CODIGO%
