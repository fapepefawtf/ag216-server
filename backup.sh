#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
kind=${1:-settings}
case $kind in
    settings|apps|debian) [[ $# -le 1 ]] || die 'Лишние аргументы.' ;;
    --restore-settings) [[ $# == 2 ]] || die 'Укажите архив настроек .gpg.' ;;
    *) die 'Использование: bash backup.sh [settings|apps|debian|--restore-settings ФАЙЛ]' ;;
esac
require_termux
lock_admin
require_setup
GPG_TTY=$(tty) || die 'Откройте интерактивный терминал для ввода фразы GnuPG.'
export GPG_TTY
backups="$HOME/ag216-backups"
mkdir -p -- "$backups"
chmod 700 -- "$backups"
work=$(mktemp -d "$backups/.work.XXXXXX")
trap 'rm -rf -- "$work"' EXIT

if [[ $kind == --restore-settings ]]; then
    [[ -f $2 ]] || die 'Архив не найден.'
    # Восстанавливаем только список публичных ключей. Из архива не извлекаются файлы.
    gpg --no-symkey-cache --decrypt -- "$2" |
        tar -xzOf - snapshot/authorized_keys > "$work/keys"
    [[ $(wc -c < "$work/keys") -le 131072 ]] || die 'Некорректный архив ключей.'
    : > "$work/verified"
    while IFS= read -r line || [[ -n $line ]]; do
        [[ -n $line ]] || continue
        key=$(normalize_key "$line") || die 'Архив содержит недопустимый ключ.'
        printf '%s\n' "$key" >> "$work/verified"
    done < "$work/keys"
    [[ -s $work/verified ]] || die 'Архив не содержит ключей. Текущий список сохранён.'
    printf 'Замена списка разрешённых ключей. Для подтверждения введите RESTORE: '
    read -r confirmation
    [[ $confirmation == RESTORE ]] || die 'Восстановление отменено.'
    atomic_install 600 "$KEYS" "$CFG/authorized_keys.before-restore"
    atomic_install 600 "$work/verified" "$KEYS"
    printf 'Ключи восстановлены. Проверьте новый вход, не закрывая локальный Termux.\n'
    exit 0
fi

export_snapshot() {
    case $kind in
        settings)
            mkdir -- "$work/snapshot"
            cp -- "$KEYS" "$work/snapshot/authorized_keys"
            {
                printf 'format=1\n'
                printf 'ssh_ipv4=%s\n' "$(ssh_setting ListenAddress)"
                printf 'password_authentication=%s\n' "$(ssh_setting PasswordAuthentication)"
                printf 'port=%s\n' "$PORT"
                [[ ! -e $STATE/wake-lock ]] || printf 'wake_lock=on\n'
            } > "$work/snapshot/settings.txt"
            dpkg-query -W > "$work/snapshot/packages.tsv"
            tar -C "$work" -czf - snapshot
            ;;
        apps)
            [[ -d $APPS && ! -L $APPS ]] || die 'Папка ~/ag216-apps недоступна.'
            tar -C "$HOME" -czf - ag216-apps
            ;;
        debian)
            command -v proot-distro >/dev/null || die 'Сначала установите Debian.'
            proot-distro backup "$DEBIAN" | gzip -c
            ;;
    esac
}

printf 'Введите отдельную фразу резервного копирования в окне GnuPG.\n'
export_snapshot | gpg --no-symkey-cache --symmetric --cipher-algo AES256 --output "$work/snapshot.gpg"
target="$backups/$kind-$(date -u +%Y%m%dT%H%M%SZ)-${work##*.}.tar.gz.gpg"
mv -T -- "$work/snapshot.gpg" "$target"
printf 'Зашифрованный архив сохранён в %s\n' "$target"
