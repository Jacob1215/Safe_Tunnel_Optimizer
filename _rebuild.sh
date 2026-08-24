#!/usr/bin/env bash
# V0.0.2 重建/启动脚本（由 Trae Agent 从 Windows 调 wsl 执行，避免多层引号崩）。
set -u

cd "$(dirname "$0")"
LOG=/tmp/sto_rebuild.log
: > "$LOG"

exec >"$LOG" 2>&1

echo "[1] docker compose down"
docker compose down || true

echo "[2] docker compose up -d --build"
docker compose up -d --build

echo "[3] health poll (max 60s)"
for i in 1 2 3 4 5 6 7 8 9 10 11 12; do
    s="-"
    if docker inspect sto-app >/dev/null 2>&1; then
        s=$(docker inspect sto-app -f '{{.State.Health.Status}}' 2>/dev/null || echo "-")
    fi
    echo "  health=$s"
    if [ "$s" = "healthy" ]; then break; fi
    sleep 5
done

echo "[4] docker ps (name/status/ports, no Go template)"
docker ps --filter name=sto-app

echo "[5] WSL IPs"
hostname -I

echo DONE
