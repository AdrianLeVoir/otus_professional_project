#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
L="$(cd -- "$(dirname -- "$0")" && pwd)"
D="$(cd -- "$(dirname -- "$0")/../../ansible/defense" && pwd)"
if [[ ! -f "$D/.configured" ]]; then echo "Сначала настройте локальный экземпляр через configure.py"; exit 2; fi
cd "$D"
export ANSIBLE_CONFIG="$D/ansible.cfg"
mkdir -p "$L/Состояние" "$L/Журналы"
exec 9>"$L/Состояние/lock"
flock -n 9 || { echo 'Другой сценарий уже выполняется.'; exit 42; }
test -z "$(find "$L/Состояние" -maxdepth 1 -name '*.json' -print -quit)" || { echo 'Сначала завершите активный аварийный сценарий.'; exit 42; }
case "${1:-}" in
 --check) exec "${ANSIBLE_PLAYBOOK:-$(command -v ansible-playbook || printf %s "$HOME/.local/bin/ansible-playbook")}" 12-fullstack-restic.yml --check </dev/null;;
 "") ;;
 *) echo 'Использование: ./09-восстановление-из-бэкапа.sh [--check]'; exit 2;;
esac
read -r -p 'Восстановить изолированный Full Stack на Nyx? Введите RESTORE-LAB: ' confirmation
[[ "$confirmation" == RESTORE-LAB ]] || exit 42
"${ANSIBLE_PLAYBOOK:-$(command -v ansible-playbook || printf %s "$HOME/.local/bin/ansible-playbook")}" 12-fullstack-restic.yml -e otus_restore_lab=true </dev/null | tee "$L/Журналы/ansible-fullstack-restic-$(date -u +%Y%m%dT%H%M%SZ).log"
