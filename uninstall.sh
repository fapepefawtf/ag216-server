#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 0 || ( $# == 1 && $1 == --purge-config ) ]] || die 'Использование: bash uninstall.sh [--purge-config]'
require_termux
command -v flock >/dev/null || die 'Служба не устанавливалась.'
lock_admin
rm -f -- "$BOOT"
remove_vpn_hook
if [[ -d $SERVICE ]]; then
    stop_service
    if sv_status >/dev/null; then
        "$PREFIX/bin/sv" -w 18 shutdown "$SERVICE" ||
            die 'Супервизор ещё завершает работу. Закройте SSH-сессии и повторите.'
    fi
fi
if [[ -e $STATE/wake-lock ]]; then
    termux-wake-unlock || printf 'Не удалось снять wakelock.\n' >&2
fi
if [[ ${1:-} == --purge-config ]]; then
    printf 'Удалить ключ хоста, настройки и файлы службы? Введите PURGE: '
    read -r confirmation
    [[ $confirmation == PURGE ]] || die 'Очистка отменена. Служба остановлена.'
    rm -rf -- "$CFG" "$APP" "$SERVICE" "$STATE/ssh-logs"
    rm -f -- "$STATE/installed" "$STATE/wake-lock"
fi
printf 'Автозапуск удалён, SSH остановлен. Debian, приложения и резервные архивы сохранены.\n'
