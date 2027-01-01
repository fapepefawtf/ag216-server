#!/usr/bin/env bash
set -euo pipefail
SOURCE_DIR=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)
source "$SOURCE_DIR/common.sh"

usage() {
    cat <<'HELP'
Проверка без изменений: bash install.sh --check [--debian]
Установка: bash install.sh --tailscale-ip 100.x.y.z
Сменить адрес: bash install.sh --tailscale-ip 100.x.y.z
Добавить публичный ключ: bash install.sh --add-key /путь/к/ключу.pub
После проверенного входа по ключу: bash install.sh --key-only
Опциональный wakelock: bash install.sh --wake-lock on|off
HELP
}

require_supported_platform() {
    local sdk=$1 abi=$2
    [[ $sdk =~ ^[1-9][0-9]{0,5}$ ]] || die 'Не удалось определить уровень API Android.'
    (( sdk >= 26 )) || die 'Требуется Android 8 (API 26) или новее.'
    case $abi in
        arm|aarch64|i686|x86_64) ;;
        *) die 'Требуется нативный ABI Termux arm, aarch64, i686 или x86_64.' ;;
    esac
}

report_memory() {
    local total available
    if read -r total available < <(awk '
        $1 == "MemTotal:" && $2 ~ /^[0-9]+$/ {total=$2}
        $1 == "MemAvailable:" && $2 ~ /^[0-9]+$/ {available=$2}
        END {if (total > 0) print total, (available == "" ? "unknown" : available)}
    ' /proc/meminfo 2>/dev/null); then
        printf 'RAM всего: %s КиБ.\n' "$total"
        if [[ $available == unknown ]]; then
            printf 'Доступная RAM: прошивка не предоставила MemAvailable.\n'
        else
            printf 'Доступная RAM: %s КиБ.\n' "$available"
        fi
        # 2 GB = 2,000,000,000 bytes, rounded up to KiB.
        if (( total < 1953125 )); then
            printf 'Предупреждение: рекомендуется не менее 2 ГБ RAM; ограничьте фоновые приложения.\n' >&2
        fi
    else
        printf 'RAM: прошивка не предоставила данные из /proc/meminfo.\n'
    fi
}

case ${1:-} in
    -h|--help|'') usage; exit 0 ;;
    --check)
        [[ $# == 1 || ( $# == 2 && $2 == --debian ) ]] ||
            die 'Использование: bash install.sh --check [--debian].'
        ;;
    --tailscale-ip|--add-key|--wake-lock) [[ $# == 2 ]] || die 'Нужен один аргумент.' ;;
    --key-only) [[ $# == 1 ]] || die 'Лишние аргументы.' ;;
    *) usage >&2; exit 2 ;;
esac
require_termux

if [[ $1 == --check || $1 == --tailscale-ip ]]; then
    sdk=$(/system/bin/getprop ro.build.version.sdk) || sdk=
    abi=$(dpkg --print-architecture) || abi=
fi

if [[ $1 == --check ]]; then
    free=$(available_kib) || free=
    printf 'Android API: %s\nABI Termux: %s\nСвободное место: %s КиБ.\n' \
        "${sdk:-не определён}" "${abi:-не определён}" "${free:-не определено}"
    report_memory
    require_supported_platform "$sdk" "$abi"
    if [[ ${2:-} == --debian ]]; then
        require_free_space "$free" "$DEBIAN_SPACE_KIB" 'Debian'
    else
        require_free_space "$free" "$BASE_SPACE_KIB" 'базовой установки'
    fi
    printf 'Локальная проверка пройдена. Tailscale и автозапуск проверьте на устройстве.\n'
    exit 0
fi

if [[ $1 == --tailscale-ip ]]; then
    valid_ip "$2" || die 'Скопируйте IPv4 самой приставки из приложения Tailscale.'
    require_supported_platform "$sdk" "$abi"
    if [[ ! -f $STATE/installed ]]; then
        free=$(available_kib) || free=
        require_free_space "$free" "$BASE_SPACE_KIB" 'базовой установки'
    fi
    # flock входит в util-linux. Начальная блокировка не требует новых пакетов:
    # pkg/dpkg самостоятельно блокируют пакетные операции.
    if ! command -v flock >/dev/null; then
        pkg update
        pkg install -y util-linux
    fi
fi
command -v flock >/dev/null || die 'Сначала выполните начальную установку.'
lock_admin

case $1 in
    --tailscale-ip)
        ip=$2
        if [[ ! -f $STATE/installed ]]; then
            pkg update
            pkg upgrade -y
            pkg install -y openssh python python-pip git runit util-linux gnupg tar gzip
        fi
        mkdir -p -- "$APP" "$CFG" "$SERVICE/log" "$STATE/ssh-logs" "$(dirname -- "$BOOT")" "$APPS"
        chmod 700 -- "$APP" "$CFG" "$STATE" "$STATE/ssh-logs"
        [[ -e $KEYS ]] || : > "$KEYS"
        chmod 600 -- "$KEYS"
        if [[ ! -s $HOST_KEY ]]; then
            [[ ! -e $HOST_KEY && ! -e $HOST_KEY.pub ]] ||
                die 'Есть неполная пара ключей хоста. Проверьте файлы локально.'
            ssh-keygen -q -t ed25519 -N '' -C ag216-server -f "$HOST_KEY"
        fi
        if [[ ! -s $HOST_KEY.pub ]]; then
            ssh-keygen -y -f "$HOST_KEY" > "$HOST_KEY.pub"
        fi
        chmod 600 -- "$HOST_KEY"
        mode=yes
        changed=yes
        if [[ -f $SSHD_CONFIG ]]; then
            mode=$(ssh_setting PasswordAuthentication)
            if [[ $(ssh_setting ListenAddress) == "$ip" ]]; then changed=no; fi
        else
            touch -- "$SERVICE/down"
        fi
        make_sshd_config "$ip" "$mode"
        for name in common.sh install.sh setup-debian.sh setup-tailscale-boot.sh start.sh stop.sh status.sh backup.sh update.sh uninstall.sh; do
            atomic_install 700 "$SOURCE_DIR/$name" "$APP/$name"
        done

        temp=$(mktemp -d "$STATE/build.XXXXXX")
        trap 'rm -rf -- "$temp"' EXIT
        {
            printf '#!%s/bin/sh\n' "$PREFIX"
            printf 'exec "%s/bin/sshd" -D -e -f "%s" 2>&1\n' "$PREFIX" "$SSHD_CONFIG"
        } > "$temp/run"
        {
            printf '#!%s/bin/sh\n' "$PREFIX"
            # shellcheck disable=SC2016
            printf '%s\n' 'case "${1:-}:${2:-}" in 0:*|*:15) exit 0;; esac'
            printf 'exec "%s/bin/sleep" 10\n' "$PREFIX"
        } > "$temp/finish"
        {
            printf '#!%s/bin/sh\n' "$PREFIX"
            printf 'exec "%s/bin/svlogd" -tt "%s"\n' "$PREFIX" "$STATE/ssh-logs"
        } > "$temp/log-run"
        {
            printf '#!%s/bin/sh\n' "$PREFIX"
            printf 'exec "%s/bin/bash" "%s/start.sh" --boot\n' "$PREFIX" "$APP"
        } > "$temp/boot"
        write_value "$STATE/ssh-logs/config" $'s131072\nn4'
        atomic_install 700 "$temp/run" "$SERVICE/run"
        atomic_install 700 "$temp/finish" "$SERVICE/finish"
        atomic_install 700 "$temp/log-run" "$SERVICE/log/run"
        atomic_install 700 "$temp/boot" "$BOOT"
        touch -- "$STATE/installed"

        if [[ $changed == yes && ! -e $SERVICE/down ]] && sv_status >/dev/null; then
            "$PREFIX/bin/sv" -w 18 restart "$SERVICE" ||
                printf 'Проверьте перезапуск через status.sh.\n' >&2
        fi
        printf 'SSH %s@%s:%s. Парольная авторизация: %s.\n' "$(id -un)" "$ip" "$PORT" "$mode"
        ssh-keygen -lf "$HOST_KEY.pub" -E sha256
        printf 'Команды установлены в %s. Для запуска выполните bash %s/start.sh\n' "$APP" "$APP"
        ;;
    --add-key)
        require_setup
        [[ -f $2 && -r $2 ]] || die 'Файл открытого ключа недоступен.'
        [[ $(wc -c < "$2") -le 16384 ]] || die 'Файл открытого ключа слишком большой.'
        mapfile -t lines < "$2"
        [[ ${#lines[@]} == 1 ]] || die 'Ожидается одна строка OpenSSH ssh-ed25519.'
        normalized=$(normalize_key "${lines[0]}") || die 'Ожидается действительный открытый ключ Ed25519.'
        if ! grep -Fxq -- "$normalized" "$KEYS"; then
            temp=$(mktemp "$CFG/.keys.XXXXXX")
            { cat -- "$KEYS"; printf '\n%s\n' "$normalized"; } | awk 'NF' > "$temp"
            mv -fT -- "$temp" "$KEYS"
        fi
        printf '%s\n' "$normalized" | ssh-keygen -lf /dev/stdin -E sha256
        ;;
    --key-only)
        require_setup
        if [[ $(ssh_setting PasswordAuthentication) == no ]]; then
            printf 'Уже действует режим входа только по ключу.\n'
            exit 0
        fi
        [[ -s $KEYS ]] || die 'Сначала добавьте открытый ключ.'
        confirmed=no
        # Сопоставляем успешную авторизацию с отпечатком ныне разрешённого ключа.
        while read -r bits fingerprint rest; do
            [[ $bits == 256 && $fingerprint == SHA256:* ]] || continue
            if [[ -f $STATE/ssh-logs/current ]] &&
                awk -v fp="$fingerprint" '
                    {sub(/\r$/, "")}
                    /Accepted publickey / && $NF == fp {found=1}
                    END {exit !found}
                ' "$STATE/ssh-logs/current"; then
                confirmed=yes
                break
            fi
        done < <(ssh-keygen -lf "$KEYS" -E sha256)
        [[ $confirmed == yes ]] || die 'Сначала успешно войдите по ключу через Tailscale и повторите команду.'
        make_sshd_config "$(ssh_setting ListenAddress)" no
        if [[ ! -e $SERVICE/down ]] && sv_status >/dev/null; then
            "$PREFIX/bin/sv" -w 18 restart "$SERVICE" ||
                die 'Файл уже переведён в режим ключей. Выполните stop.sh и start.sh локально.'
        fi
        printf 'Парольная авторизация отключена. Проверьте новый вход обоими клиентами.\n'
        ;;
    --wake-lock)
        require_setup
        case $2 in
            on) touch -- "$STATE/wake-lock"
                [[ -e $SERVICE/down ]] || termux-wake-lock ;;
            off) rm -f -- "$STATE/wake-lock"
                termux-wake-unlock ;;
            *) die 'Укажите on или off.' ;;
        esac
        ;;
esac
