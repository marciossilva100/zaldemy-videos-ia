@echo off
rem Publica no TikTok o video do dia (gera antes, se ainda nao existir). Log em logs\AAAA-MM-DD_tiktok.log.
setlocal
cd /d "%~dp0.."
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

if not exist "logs" mkdir logs
for /f %%i in ('powershell -NoProfile -Command "Get-Date -Format yyyy-MM-dd"') do set "HOJE=%%i"

".venv\Scripts\python.exe" tiktok\run_daily.py --gerar-se-faltar %* >> "logs\%HOJE%_tiktok.log" 2>&1
set "CODIGO=%ERRORLEVEL%"
echo Saida: %CODIGO% (log em logs\%HOJE%_tiktok.log)
exit /b %CODIGO%
