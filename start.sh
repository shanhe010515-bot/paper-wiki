#!/usr/bin/env bash
set -e
echo "Starting Paper Wiki MVP at http://127.0.0.1:8765 ..."
exec /home/colorful/.venvs/paper-wiki-mvp/bin/uvicorn backend.app:app --app-dir /mnt/d/paper-wiki-mvp --host 0.0.0.0 --port 8765
