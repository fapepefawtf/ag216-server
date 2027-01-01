#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 0 ]] || die 'Использование: bash update.sh'
require_termux
require_setup
[[ -z ${SSH_CONNECTION:-} ]] || die 'Выполните обновление в локальном Termux на приставке.'
[[ -e $SERVICE/down ]] || die 'Сначала выполните stop.sh, затем запустите update.sh.'
bash "$APP/backup.sh" settings
lock_admin
[[ -e $SERVICE/down ]] || die 'Служба снова включена. Остановите её перед обновлением.'
pkg update
pkg upgrade
"$PREFIX/bin/sshd" -t -f "$SSHD_CONFIG"
printf 'Проверка пакетов и конфигурации завершена. Выполните start.sh и проверьте новое SSH-подключение.\n'
