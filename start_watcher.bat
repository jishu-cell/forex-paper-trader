@echo off
cd /d "%USERPROFILE%\.gemini\antigravity\scratch\forex-paper-trader"
start "Forex Live Watcher" /min pythonw.exe live_watcher.py
start "Forex Live Web Server" /min pythonw.exe live_server.py
timeout /t 2 >nul
start http://127.0.0.1:8767
echo India Forex Live Watcher + Web App (http://127.0.0.1:8767) started.
