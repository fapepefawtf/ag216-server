#!/usr/bin/env bash
# shellcheck disable=SC2034
# Общие пути и управление одной службой runit.
set -euo pipefail
umask 077

APP="$HOME/.local/share/ag216-server"
CFG="$HOME/.config/ag216-server"
STATE="$HOME/.local/state/ag216-server"
SERVICE="$STATE/service"
BOOT="$HOME/.termux/boot/90-ag216-server"
VPN_BOOT="$HOME/.termux/boot/80-ag216-tailscale"
KEYS="$CFG/authorized_keys"
SSHD_CONFIG="$CFG/sshd_config"
HOST_KEY="$CFG/ssh_host_ed25519_key"
APPS="$HOME/ag216-apps"
PORT=8022
DEBIAN=ag216-debian
BASE_SPACE_KIB=1048576
DEBIAN_SPACE_KIB=2097152

die() { printf 'Ошибка: %s\n' "$*" >&2; exit 1; }

require_termux() {
    [[ ${PREFIX:-} == /data/data/com.termux/files/usr &&
       $HOME == /data/data/com.termux/files/home ]] ||
        die 'Запустите команду в основном профиле официального Termux.'
    [[ -x /system/bin/getprop ]] || die 'Android getprop недоступен.'
}

lock_admin() {
    mkdir -p -- "$STATE"
    exec 9>"$STATE/admin.lock"
    flock -n 9 || die 'Другая команда управления уже выполняется. Повторите позже.'
}

require_setup() {
    [[ -s $SSHD_CONFIG && -x $SERVICE/run ]] ||
        die 'Сначала выполните install.sh из распакованного проекта.'
}

valid_ip() {
    local a b c d
    [[ $1 =~ ^100\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})\.(0|[1-9][0-9]{0,2})$ ]] || return 1
    IFS=. read -r a b c d <<< "$1"
    [[ $a == 100 ]] && (( b >= 64 && b <= 127 && c <= 255 && d <= 255 ))
}

write_value() {
    local file=$1 value=$2 temp
    temp=$(mktemp "${file}.XXXXXX")
    printf '%s\n' "$value" > "$temp"
    mv -fT -- "$temp" "$file"
}

atomic_install() {
    local mode=$1 input=$2 target=$3 temp
    temp=$(mktemp "${target}.XXXXXX")
    if ! install -m "$mode" -- "$input" "$temp" || ! mv -fT -- "$temp" "$target"; then
        rm -f -- "$temp"
        return 1
    fi
}

ssh_setting() {
    awk -v key="$1" '$1 == key {print $2; exit}' "$SSHD_CONFIG"
}

make_sshd_config() {
    local ip=$1 mode=$2 user temp
    valid_ip "$ip" || die 'Укажите IPv4 приставки из Tailscale (100.64.0.0/10).'
    [[ $mode == yes || $mode == no ]] || die 'Недопустимый режим пароля.'
    user=$(id -un)
    [[ $user =~ ^[a-zA-Z0-9_][a-zA-Z0-9_-]*$ ]] || die 'Не удалось определить имя пользователя Termux.'
    temp=$(mktemp "$CFG/.sshd.XXXXXX")
    cat > "$temp" <<CONFIG
Port $PORT
AddressFamily inet
ListenAddress $ip
HostKey "$HOST_KEY"
AuthorizedKeysFile "$KEYS"
PidFile none
AllowUsers $user@100.64.0.0/10
PermitRootLogin no
StrictModes yes
PubkeyAuthentication yes
PubkeyAcceptedAlgorithms ssh-ed25519
PasswordAuthentication $mode
KbdInteractiveAuthentication no
PermitEmptyPasswords no
AuthenticationMethods $(if [[ $mode == no ]]; then printf publickey; else printf any; fi)
LoginGraceTime 30
MaxAuthTries 3
MaxStartups 4:30:8
MaxSessions 4
ClientAliveInterval 60
ClientAliveCountMax 3
AllowTcpForwarding local
PermitOpen 127.0.0.1:*
GatewayPorts no
AllowStreamLocalForwarding no
AllowAgentForwarding no
X11Forwarding no
PermitTunnel no
PermitUserEnvironment no
Subsystem sftp internal-sftp
LogLevel VERBOSE
CONFIG
    if ! "$PREFIX/bin/sshd" -t -f "$temp"; then
        rm -f -- "$temp"
        die 'OpenSSH отклонил конфигурацию. Текущий файл сохранён.'
    fi
    mv -fT -- "$temp" "$SSHD_CONFIG"
}

normalize_key() {
    local line=$1 mark blob
    IFS=$' \t' read -r mark blob _ <<< "${line%$'\r'}"
    [[ $mark == ssh-ed25519 && ${blob:-} =~ ^[A-Za-z0-9+/]{68}$ ]] || return 1
    printf 'ssh-ed25519 %s\n' "$blob" | ssh-keygen -l -f /dev/stdin >/dev/null 2>&1 || return 1
    printf 'ssh-ed25519 %s\n' "$blob"
}

sv_status() {
    LC_ALL=C "$PREFIX/bin/sv" status "$SERVICE" 2>/dev/null
}

start_service() {
    local supervisor
    rm -f -- "$SERVICE/down"
    if ! sv_status >/dev/null; then
        # FD 9 принадлежит команде управления. Демон не должен держать эту блокировку.
        nohup "$PREFIX/bin/runsv" "$SERVICE" </dev/null >/dev/null 2>&1 9>&- &
    fi
    for _ in {1..25}; do
        if sv_status >/dev/null; then
            "$PREFIX/bin/sv" -w 3 up "$SERVICE"
            supervisor=$(sv_status || true)
            printf '%s\n' "$supervisor"
            return 0
        fi
        sleep 0.2
    done
    die 'runsv не запустился. Проверьте Termux и вывод status.sh.'
}

stop_service() {
    touch -- "$SERVICE/down"
    if sv_status >/dev/null; then
        "$PREFIX/bin/sv" -w 18 down "$SERVICE" || die 'OpenSSH не подтвердил остановку.'
    fi
}

available_kib() { LC_ALL=C df -Pk -- "$HOME" | awk 'NR == 2 {print $4}'; }

require_free_space() {
    local free=$1 minimum=$2 component=$3
    [[ $free =~ ^[0-9]{1,14}$ ]] || die 'Не удалось определить свободное место.'
    (( 10#$free >= minimum )) ||
        die "Для $component освободите минимум $((minimum / 1048576)) ГиБ во внутреннем хранилище."
}

# Identify our hook (including the first release), never overwrite unrelated code on uninstall.
managed_vpn_hook() {
    [[ -f $1 && ! -L $1 ]] || return 1
    grep -Fxq '# AG216_MANAGED_TAILSCALE_BOOT_V1' "$1" ||
        { grep -Fxq 'connect=(start -a com.tailscale.ipn.CONNECT_VPN -p com.tailscale.ipn)' "$1" &&
          grep -Fq 'ag216-server/tailscale-boot.log' "$1"; }
}

remove_vpn_hook() {
    # Never touch a hook that the user has replaced after installation.
    if [[ -e $VPN_BOOT || -L $VPN_BOOT ]]; then
        if ! managed_vpn_hook "$VPN_BOOT"; then
            printf 'Сторонний сценарий Tailscale сохранён.\n'
            return 0
        fi
        if [[ -f $STATE/tailscale-boot.previous ]]; then
            local mode=700
            if [[ -f $STATE/tailscale-boot.previous-mode ]]; then
                read -r mode < "$STATE/tailscale-boot.previous-mode"
                [[ $mode =~ ^[0-7]{3}$ ]] || die 'Некорректный режим предыдущего сценария.'
            fi
            atomic_install "$mode" "$STATE/tailscale-boot.previous" "$VPN_BOOT"
            rm -f -- "$STATE/tailscale-boot.previous" "$STATE/tailscale-boot.previous-mode"
            printf 'Предыдущий сценарий Tailscale восстановлен.\n'
        else
            rm -f -- "$VPN_BOOT"
        fi
    fi
}
