#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd -- "$(dirname -- "$0")"
mkdir -p Журналы Состояние
mkdir -p Журналы
python3 -u control.py stop rhea "$@" 2>&1 | tee "Журналы/stop-rhea-$(date -u +%Y%m%dT%H%M%SZ).log"
