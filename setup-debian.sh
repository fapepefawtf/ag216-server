#!/usr/bin/env bash
set -euo pipefail
source "$(dirname -- "${BASH_SOURCE[0]}")/common.sh"
[[ $# == 0 ]] || die 'Использование: bash setup-debian.sh'
require_termux
lock_admin
require_setup

base="$PREFIX/var/lib/proot-distro"
image=debian:bookworm
if [[ ! -d $base/containers/$DEBIAN/rootfs && ! -d $base/installed-rootfs/$DEBIAN ]]; then
    free=$(available_kib)
    [[ $free =~ ^[0-9]+$ ]] || die 'Не удалось определить свободное место.'
    (( free >= 2097152 )) ||
        die 'Для Debian освободите минимум 2 ГиБ во внутреннем хранилище.'
    if ! command -v proot-distro >/dev/null; then
        pkg update
        pkg install -y proot-distro
    fi
    version=$(dpkg-query -W -f='${Version}' proot-distro)
    if dpkg --compare-versions "$version" ge 5; then
        proot-distro install --name "$DEBIAN" "$image"
    elif dpkg --compare-versions "$version" ge 4; then
        proot-distro install --override-alias "$DEBIAN" debian
    else
        die 'Обновите proot-distro до версии 4 или новее.'
    fi
fi
printf 'Проверка дистрибутива и ABI Debian:\n'
proot-distro login --isolated "$DEBIAN" -- /bin/sh -c 'cat /etc/os-release; dpkg --print-architecture'
printf 'Для входа выполните proot-distro login --isolated %s\n' "$DEBIAN"
