@echo off
schtasks /Run /TN "Agent Stan" >nul 2>&1
timeout /t 3 >nul
start "" http://localhost:8765
