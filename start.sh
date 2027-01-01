#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 0 || ( $# == 1 && $1 == --boot ) ]] || die 'Использование: bash start.sh [--boot]'
require_termux
lock_admin
require_setup
if [[ ${1:-} == --boot && -e $SERVICE/down ]]; then
    exit 0
fi
if [[ -f $STATE/wake-lock ]]; then
    termux-wake-lock || printf 'Wakelock недоступен. Проверьте настройки Android.\n' >&2
fi
"$PREFIX/bin/sshd" -t -f "$SSHD_CONFIG"
if [[ ${1:-} == --boot ]]; then
    if sv_status >/dev/null; then
        exit 0
    fi
    printf 'Запускаю супервизор SSH как задачу Termux:Boot.\n'
    # Termux отслеживает задачу загрузки, пока runsv остаётся её процессом.
    # Блокировка управления должна освободиться сразу после запуска.
    exec "$PREFIX/bin/runsv" "$SERVICE" 9>&-
fi
start_service
printf 'Ожидаемый адрес SSH: %s:%s. Доступность проверяется с клиента Tailscale.\n' "$(ssh_setting ListenAddress)" "$PORT"
