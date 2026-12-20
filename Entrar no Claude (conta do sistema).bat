@echo off
title Entrar no Claude - conta do sistema
rem Login do Claude usado SO pelo sistema de banners (fica em secrets\claude_conta_sistema).
rem A conta do Claude Code do VS Code nao muda.
set "CLAUDE_CONFIG_DIR=%~dp0secrets\claude_conta_sistema"
if not exist "%CLAUDE_CONFIG_DIR%" mkdir "%CLAUDE_CONFIG_DIR%"
set "EXT="
for /f "delims=" %%i in ('dir /b /ad /o-d "%USERPROFILE%\.vscode\extensions\anthropic.claude-code-*-win32-x64" 2^>nul') do if not defined EXT set "EXT=%%i"
if not defined EXT (
  echo Nao achei o Claude Code do VS Code.
  pause
  exit /b 1
)
echo.
echo  1. Escolha o tema (Enter) e depois "Claude account with subscription".
echo  2. Entre com a conta que o SISTEMA deve usar.
echo  3. Quando aparecer a caixa para conversar, digite /exit e feche esta janela.
echo.
"%USERPROFILE%\.vscode\extensions\%EXT%\resources\native-binary\claude.exe"
pause
