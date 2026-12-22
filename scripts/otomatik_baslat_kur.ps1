# Windows'a giriş yaptığında İlan Radar'ı (Ollama + web uygulaması) arka planda başlatan görev oluşturur.
# Uygulama açıkken her 12 saatte bir (Ayarlar'dan değişir) kendi kendine tarama yapar.
# Kaldırmak için: scripts\otomatik_baslat_kaldir.ps1
$root = Split-Path -Parent $PSScriptRoot
$action = New-ScheduledTaskAction -Execute 'conhost.exe' `
    -Argument "--headless powershell.exe -NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$root\scripts\run.ps1`""
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName 'IlanRadar' -Action $action -Trigger $trigger -Settings $settings `
    -Description 'İlan Radar: iş/staj/burs tarayıcısı' -Force | Out-Null
Write-Host "Kuruldu: Windows'a her girişte İlan Radar arka planda başlayacak (http://127.0.0.1:8765)."
