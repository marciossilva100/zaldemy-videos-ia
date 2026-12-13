# Registra a tarefa diaria "Zaldemy TikTok", que publica o video do dia no horario do tiktok\config.toml.
$ErrorActionPreference = 'Stop'
$pasta = Split-Path -Parent $MyInvocation.MyCommand.Path
$raiz = Split-Path -Parent $pasta
$linha = Select-String -Path (Join-Path $pasta 'config.toml') -Pattern '^\s*horario_publicacao\s*=\s*"([0-2]\d:[0-5]\d)"' | Select-Object -First 1
$horario = if ($linha) { $linha.Matches[0].Groups[1].Value } else { '12:00' }
$bat = Join-Path $pasta 'publicar.bat'

$acao = New-ScheduledTaskAction -Execute 'cmd.exe' -Argument "/c `"`"$bat`"`"" -WorkingDirectory $raiz
# RandomDelay: comeca de 0 a 15 min depois do horario (nao publica todo dia no mesmo minuto).
$gatilho = New-ScheduledTaskTrigger -Daily -At $horario -RandomDelay (New-TimeSpan -Minutes 15)
# StartWhenAvailable: se o PC estava desligado no horario, roda assim que ligar.
# WakeToRun: se o PC estiver em suspensao, acorda para rodar.
# A tarefa roda com o seu usuario logado, porque o robo abre uma janela do Chrome.
$config = New-ScheduledTaskSettingsSet -StartWhenAvailable -WakeToRun -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 14)

Register-ScheduledTask -TaskName 'Zaldemy TikTok' -Action $acao -Trigger $gatilho -Settings $config `
    -Description 'Publica no TikTok o video diario do Zaldemy' -Force | Out-Null

Write-Host "Tarefa 'Zaldemy TikTok' agendada para $horario todos os dias (usuario $env:USERNAME)."
