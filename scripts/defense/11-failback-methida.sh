#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
cd -- "$(dirname -- "$0")"
mkdir -p Журналы Состояние
python3 -u failover.py failback "$@" 2>&1 | tee "Журналы/failback-methida-$(date -u +%Y%m%dT%H%M%SZ).log"
