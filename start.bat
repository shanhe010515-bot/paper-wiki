@echo off
title Paper Wiki MVP
echo Starting Paper Wiki MVP via WSL...
start "" "http://127.0.0.1:8765"
wsl /home/colorful/.venvs/paper-wiki-mvp/bin/uvicorn backend.app:app --app-dir /mnt/d/paper-wiki-mvp --host 0.0.0.0 --port 8765
pause
