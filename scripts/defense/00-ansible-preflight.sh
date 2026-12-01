#!/usr/bin/env bash
set -Eeuo pipefail
umask 077
D="$(cd -- "$(dirname -- "$0")/../../ansible/defense" && pwd)"
if [[ ! -f "$D/.configured" ]]; then echo "Сначала настройте локальный экземпляр через configure.py"; exit 2; fi
cd "$D"
export ANSIBLE_CONFIG="$D/ansible.cfg"
exec "${ANSIBLE_PLAYBOOK:-$(command -v ansible-playbook || printf %s "$HOME/.local/bin/ansible-playbook")}" 00-preflight.yml "$@" </dev/null
