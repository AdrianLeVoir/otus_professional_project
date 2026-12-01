#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
D="$(cd -- "$(dirname -- "$0")/../../ansible/defense" && pwd)"
if [[ ! -f "$D/.configured" ]]; then echo "Сначала настройте локальный экземпляр через configure.py"; exit 2; fi
cd "$D"
export ANSIBLE_CONFIG="$D/ansible.cfg"
if [[ "${1:-}" == "--check" ]]; then
 exec "${ANSIBLE_PLAYBOOK:-$(command -v ansible-playbook || printf %s "$HOME/.local/bin/ansible-playbook")}" 06-full-backup-restore.yml --check </dev/null
fi
read -r -p 'Запустить изолированный restore Aletheia? Введите RESTORE-LAB: ' confirmation
[[ "$confirmation" == RESTORE-LAB ]] || exit 42
exec "${ANSIBLE_PLAYBOOK:-$(command -v ansible-playbook || printf %s "$HOME/.local/bin/ansible-playbook")}" 06-full-backup-restore.yml -e otus_restore_lab=true </dev/null
