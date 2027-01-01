#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 0 ]] || die 'Использование: bash status.sh'
require_termux
require_setup

printf 'Android %s, ABI Termux %s, ядер доступно %s\n' \
    "$(/system/bin/getprop ro.build.version.release)" "$(dpkg --print-architecture)" "$(nproc)"
uptime 2>/dev/null || true
cpu_sample() {
    awk '/^cpu / && NF >= 5 {total=0; for(i=2;i<=9 && i<=NF;i++) total+=$i; print total, $5+$6; exit}' /proc/stat 2>/dev/null
}
if read -r total1 idle1 < <(cpu_sample); then
    sleep 1
    if read -r total2 idle2 < <(cpu_sample) && (( total2 > total1 )); then
        awk -v t="$((total2-total1))" -v i="$((idle2-idle1))" \
            'BEGIN {printf "CPU, средняя загрузка за секунду: %.1f%%\n", 100*(t-i)/t}'
    fi
else
    printf 'CPU: прошивка не предоставила доступ к /proc/stat.\n'
fi
if [[ -r /proc/meminfo ]] && memory=$(awk '
    /^MemTotal:/ {total=$2}
    /^MemAvailable:/ {available=$2}
    END {
        if (!total) exit 1
        printf "RAM: всего %.0f МиБ", total/1024
        if (available) printf ", доступно %.0f МиБ", available/1024
        printf "\n"
    }' /proc/meminfo 2>/dev/null); then
    printf '%s\n' "$memory"
else
    printf 'RAM: прошивка не предоставила доступ к /proc/meminfo.\n'
fi
df -h "$HOME"

found=no
for sensor in /sys/class/thermal/thermal_zone*/temp; do
    [[ -r $sensor ]] || continue
    value=$(cat -- "$sensor" 2>/dev/null) || continue
    [[ $value =~ ^-?[0-9]{1,6}$ ]] || continue
    type=$(cat -- "${sensor%/*}/type" 2>/dev/null) || type=${sensor%/*}
    if awk -v type="$type" -v v="$value" 'BEGIN {
        if (v >= 1000 || v <= -1000) v/=1000
        if (v < -30 || v > 150) exit 1
        printf "Температура %s: %.1f °C\n", type, v
    }'; then
        found=yes
    fi
done
[[ $found == yes ]] || printf 'Температуры: доступных датчиков thermal_zone нет.\n'

printf 'SSH %s@%s:%s, PasswordAuthentication=%s\n' "$(id -un)" \
    "$(ssh_setting ListenAddress)" "$PORT" "$(ssh_setting PasswordAuthentication)"
if [[ -e $SERVICE/down ]]; then
    printf 'Автозапуск SSH приостановлен.\n'
fi
sv_status || printf 'Супервизор SSH сейчас недоступен.\n'
if [[ -r $STATE/ssh-logs/current ]]; then
    awk '{sub(/\r$/, "")} /Server listening on |Cannot bind any address|Bind to port .*failed/ {line=$0} END {if (line) print "Последняя запись о привязке: " line}' \
        "$STATE/ssh-logs/current"
fi
if [[ -x $BOOT ]]; then printf 'Сценарий Termux:Boot установлен.\n'; fi
if [[ -f $STATE/wake-lock ]]; then printf 'Запрос wakelock включён.\n'; fi
if [[ -d $PREFIX/var/lib/proot-distro/containers/$DEBIAN/rootfs ||
      -d $PREFIX/var/lib/proot-distro/installed-rootfs/$DEBIAN ]]; then
    printf 'Debian %s установлен, запускается по требованию.\n' "$DEBIAN"
fi
printf 'Статус VPN проверьте в Tailscale. Для проверки SSH подключитесь с разрешённого клиента.\n'
