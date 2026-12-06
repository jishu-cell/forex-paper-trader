@echo off
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -like '*forex-paper-trader*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
echo Stopped India Forex Live Watcher and Web Server.
