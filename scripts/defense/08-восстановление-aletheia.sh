#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd -- "$(dirname -- "$0")"
mkdir -p Журналы Состояние
mkdir -p Журналы
python3 -u control.py restore aletheia "$@" 2>&1 | tee "Журналы/restore-aletheia-$(date -u +%Y%m%dT%H%M%SZ).log"
