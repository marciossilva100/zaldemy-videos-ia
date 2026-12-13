@echo off
rem Cria a .venv, instala as dependencias e o Chromium do Playwright.
setlocal
cd /d "%~dp0"

set "PY=python"
where py >nul 2>nul && set "PY=py -3"

if not exist ".venv\Scripts\python.exe" (
    echo Criando o ambiente virtual .venv ...
    %PY% -m venv .venv || goto erro
)

echo Instalando as dependencias ...
".venv\Scripts\python.exe" -m pip install --upgrade pip || goto erro
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto erro

echo Instalando o Chromium do Playwright ...
".venv\Scripts\python.exe" -m playwright install chromium || goto erro

if not exist ".env" (
    copy ".env.example" ".env" >nul
    echo Criei o arquivo .env: abra e coloque a chave do Google TTS.
)

if not exist "logs" mkdir logs
echo.
echo Instalacao concluida.
if "%~1"=="" pause
exit /b 0

:erro
echo.
echo ERRO na instalacao. Veja as mensagens acima.
if "%~1"=="" pause
exit /b 1
