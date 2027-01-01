#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 0 ]] || die 'Использование: bash stop.sh'
require_termux
lock_admin
require_setup
stop_service
if [[ -f $STATE/wake-lock ]]; then
    termux-wake-unlock || printf 'Не удалось снять wakelock.\n' >&2
fi
printf 'Приём новых SSH-подключений остановлен. Для возобновления выполните start.sh.\n'
