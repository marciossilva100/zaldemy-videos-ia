# Chamado pelo agendar_tarefa.bat. Registra a tarefa diaria "Zaldemy Banners".
$ErrorActionPreference = 'Stop'
$pasta = Split-Path -Parent $MyInvocation.MyCommand.Path
$cfg = Get-Content -Raw -Encoding UTF8 (Join-Path $pasta 'config.json') | ConvertFrom-Json
$horario = if ($cfg.horario) { $cfg.horario } else { '06:00' }
$rodar = Join-Path $pasta 'rodar.bat'

# cmd /c com o caminho entre aspas funciona mesmo com espacos no nome da pasta.
$acao = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/c `"`"$rodar`"`"" -WorkingDirectory $pasta
$gatilho = New-ScheduledTaskTrigger -Daily -At $horario
# StartWhenAvailable: se o PC estava desligado no horario, roda assim que ligar.
# WakeToRun: se o PC estiver em suspensao, acorda para rodar.
$config = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2)

Register-ScheduledTask -TaskName 'Zaldemy Banners' -Action $acao -Trigger $gatilho -Settings $config `
    -Description 'Gera os banners e videos diarios do Zaldemy' -Force | Out-Null

Write-Host "Tarefa 'Zaldemy Banners' agendada para $horario todos os dias (usuario $env:USERNAME)."
Write-Host "Ela roda com o seu usuario do Windows, o mesmo em que o Claude Code esta logado."
