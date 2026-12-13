@echo off
rem Registra (ou atualiza) a tarefa diaria "Zaldemy Banners" no Agendador de Tarefas.
rem O horario vem do campo "horario" do config.json.
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0agendar_tarefa.ps1"
set "CODIGO=%ERRORLEVEL%"
if "%~1"=="" pause
exit /b %CODIGO%
