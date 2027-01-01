#!/usr/bin/env bash
set -euo pipefail
source "$HOME/.local/share/ag216-server/common.sh"
[[ $# == 0 ]] || die 'Использование: bash setup-tailscale-boot.sh'
require_termux
lock_admin
require_setup

vpn_boot="$VPN_BOOT"
mkdir -p -- "$(dirname -- "$vpn_boot")"
temp=$(mktemp "$STATE/tailscale-boot.XXXXXX")
trap 'rm -f -- "$temp"' EXIT
printf '#!%s/bin/bash\n' "$PREFIX" > "$temp"
cat >> "$temp" <<'BOOT_SCRIPT'
# AG216_MANAGED_TAILSCALE_BOOT_V1
set -eu
umask 077
exec > "$HOME/.local/state/ag216-server/tailscale-boot.log" 2>&1
source "$HOME/.local/share/ag216-server/common.sh"
ip=$(ssh_setting ListenAddress)
valid_ip "$ip" || die 'В конфигурации OpenSSH нет ожидаемого IPv4 Tailscale.'

vpn_ready() {
    "$PREFIX/bin/python" -c 'import socket, sys; socket.socket().bind((sys.argv[1], 0))' "$ip" 2>/dev/null
}

connect=(start -a com.tailscale.ipn.CONNECT_VPN -p com.tailscale.ipn)
date
printf 'Ожидаю адрес Tailscale %s.\n' "$ip"
sleep 20
for attempt in termux android termux android; do
    if vpn_ready; then
        printf 'Адрес VPN %s доступен.\n' "$ip"
        exit 0
    fi

    printf 'Запрос подключения через %s.\n' "$attempt"
    if [[ $attempt == termux && -x $PREFIX/bin/am ]]; then
        "$PREFIX/bin/am" "${connect[@]}" || printf 'Команда Termux am завершилась ошибкой.\n'
    else
        /system/bin/am start --user 0 "${connect[@]:1}" || printf 'Команда Android am завершилась ошибкой.\n'
    fi

    for _ in {1..5}; do
        sleep 5
        if vpn_ready; then
            printf 'Адрес VPN %s доступен.\n' "$ip"
            exit 0
        fi
    done
done
die 'Адрес Tailscale не появился после четырёх попыток.'
BOOT_SCRIPT
"$PREFIX/bin/bash" -n "$temp"

if [[ -L $vpn_boot ]]; then
    die 'Сценарий Tailscale является символической ссылкой. Сохраните его отдельно.'
fi
if [[ -f $vpn_boot ]] && ! managed_vpn_hook "$vpn_boot"; then
    [[ ! -e $STATE/tailscale-boot.previous ]] ||
        die 'Есть сохранённый сценарий Tailscale. Не заменяю новый сторонний файл.'
    write_value "$STATE/tailscale-boot.previous-mode" "$(stat -c '%a' "$vpn_boot")"
    atomic_install 600 "$vpn_boot" "$STATE/tailscale-boot.previous"
fi
atomic_install 700 "$temp" "$vpn_boot"
printf 'Правило Termux:Boot установлено: %s\n' "$vpn_boot"
printf 'После перезагрузки журнал появится в %s/tailscale-boot.log\n' "$STATE"
