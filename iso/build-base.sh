#!/bin/bash
# Baut einmalig das Basis-Livesystem fuer bootfaehige Forever-Images
# (Arch Linux + FS-UAE + VICE + cage-Kiosk). Laeuft ohne root ueber einen
# User-Namespace. Ergebnis: work/base/{vmlinuz-linux,initramfs-linux.img,airootfs.sfs}
#
#   ./build-base.sh            bauen (Downloads werden in work/pkgcache gecacht)
#   ./build-base.sh --clean    Arbeitsverzeichnisse (nicht den Paketcache) loeschen
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="${FOREVER_ISO_WORK:-$HERE/work}"

if [ "$(id -u)" != 0 ]; then
    exec unshare --map-auto --map-root-user --mount --pid --fork --kill-child -- "$0" "$@"
fi

# Dateien im Root gehoeren gemappten UIDs -> nur im Namespace loeschbar
if [ "${1:-}" = "--clean" ]; then
    rm -rf "$WORK/root" "$WORK/tools" "$WORK/base" "$WORK"/stage-*
    echo "Arbeitsverzeichnisse geloescht (Paketcache bleibt: $WORK/pkgcache)."
    exit 0
fi

LIVE_PKGS=(
    base linux mkinitcpio mkinitcpio-archiso amd-ucode intel-ucode
    linux-firmware-whence linux-firmware-amdgpu linux-firmware-intel
    linux-firmware-radeon linux-firmware-nvidia
    mesa cage xorg-xwayland fs-uae vice python python-gobject polkit
    pipewire pipewire-alsa pipewire-pulse wireplumber alsa-utils
    ttf-dejavu
)
TOOL_PKGS=(bash coreutils squashfs-tools libisoburn grub mtools dosfstools)

ROOT="$WORK/root"
TOOLS="$WORK/tools"
BASE="$WORK/base"
mkdir -p "$WORK/pkgcache" "$ROOT" "$TOOLS" "$BASE"

# --- pacman-Umgebung -------------------------------------------------------
cat > "$WORK/pacman.conf" <<'EOF'
[options]
Architecture = auto
CheckSpace
ParallelDownloads = 6
DisableSandbox
SigLevel = Required DatabaseOptional
LocalFileSigLevel = Optional

[core]
Include = /etc/pacman.d/mirrorlist

[extra]
Include = /etc/pacman.d/mirrorlist
EOF
if [ ! -f "$WORK/gnupg/pubring.gpg" ]; then
    mkdir -p "$WORK/gnupg"
    cp /etc/pacman.d/gnupg/{pubring.gpg,trustdb.gpg,gpg.conf} "$WORK/gnupg/"
    chmod 700 "$WORK/gnupg"
fi

prepare_root() {  # API-Dateisysteme fuer chroot/pacman-Hooks
    local r="$1"
    mkdir -p "$r"/{proc,sys,dev,run,tmp,etc/pacman.d/hooks} "$r/var/lib/pacman"
    mountpoint -q "$r" || mount --bind "$r" "$r"
    mountpoint -q "$r/proc" || mount -t proc proc "$r/proc"
    mountpoint -q "$r/sys" || mount --rbind /sys "$r/sys"
    mountpoint -q "$r/dev" || mount --rbind /dev "$r/dev"
    mountpoint -q "$r/run" || mount -t tmpfs run "$r/run"
    mountpoint -q "$r/tmp" || mount -t tmpfs tmp "$r/tmp"
    cp -L /etc/resolv.conf "$r/etc/resolv.conf" 2>/dev/null || true
}

install_pkgs() {
    local r="$1"; shift
    pacman -Syu --root "$r" --dbpath "$r/var/lib/pacman" --cachedir "$WORK/pkgcache" \
        --gpgdir "$WORK/gnupg" --config "$WORK/pacman.conf" --hookdir "$r/etc/pacman.d/hooks" \
        --noconfirm --needed "$@"
}

# --- Werkzeug-Root (mksquashfs, xorriso, grub) ------------------------------
echo "==> Werkzeuge"
prepare_root "$TOOLS"
install_pkgs "$TOOLS" "${TOOL_PKGS[@]}"

# --- Live-Root ---------------------------------------------------------------
echo "==> Livesystem"
prepare_root "$ROOT"
mkdir -p "$ROOT/etc/mkinitcpio.d" "$ROOT/etc/mkinitcpio.conf.d"
cat > "$ROOT/etc/mkinitcpio.conf.d/forever.conf" <<'EOF'
HOOKS=(base udev microcode modconf archiso archiso_loop_mnt block filesystems keyboard)
COMPRESSION="zstd"
EOF
cat > "$ROOT/etc/mkinitcpio.d/linux.preset" <<'EOF'
ALL_kver='/boot/vmlinuz-linux'
PRESETS=('default')
default_image="/boot/initramfs-linux.img"
EOF
install_pkgs "$ROOT" "${LIVE_PKGS[@]}"

echo "==> Konfiguration"
echo forever > "$ROOT/etc/hostname"
sed -i 's/^#\(de_DE.UTF-8\)/\1/; s/^#\(en_US.UTF-8\)/\1/' "$ROOT/etc/locale.gen"
chroot "$ROOT" locale-gen >/dev/null
echo "LANG=de_DE.UTF-8" > "$ROOT/etc/locale.conf"
echo "KEYMAP=de-latin1" > "$ROOT/etc/vconsole.conf"
ln -sf /usr/share/zoneinfo/Europe/Berlin "$ROOT/etc/localtime"

chroot "$ROOT" id forever >/dev/null 2>&1 || \
    chroot "$ROOT" useradd -m -G audio,video,input -s /bin/bash forever
chroot "$ROOT" passwd -d forever >/dev/null
chroot "$ROOT" passwd -d root >/dev/null

mkdir -p "$ROOT/etc/systemd/system/getty@tty1.service.d"
cat > "$ROOT/etc/systemd/system/getty@tty1.service.d/autologin.conf" <<'EOF'
[Service]
ExecStart=
ExecStart=-/sbin/agetty -o '-p -f -- \\u' --noclear --skip-login --nonewline --noissue --autologin forever %I $TERM
TTYVTDisallocate=no
EOF
mkdir -p "$ROOT/etc/systemd/journald.conf.d"
printf '[Journal]\nStorage=volatile\n' > "$ROOT/etc/systemd/journald.conf.d/volatile.conf"
echo "kernel.printk = 3 3 3 3" > "$ROOT/etc/sysctl.d/20-quiet-printk.conf"
: > "$ROOT/etc/motd"

# Startkette: tty1-Autologin -> forever-session -> cage -> Boot-Skript von der ISO
cat > "$ROOT/home/forever/.bash_profile" <<'EOF'
if [ "$(tty)" = /dev/tty1 ]; then
    exec /usr/local/bin/forever-session
fi
EOF
chroot "$ROOT" chown forever:forever /home/forever/.bash_profile
cat > "$ROOT/usr/local/bin/forever-session" <<'EOF'
#!/bin/sh
# Wird nach dem Autologin auf tty1 gestartet.
DATA=/run/archiso/bootmnt/forever
[ -f "$DATA/session.env" ] && . "$DATA/session.env"
export XKB_DEFAULT_LAYOUT="${FOREVER_KEYMAP:-de}"
export SDL_VIDEODRIVER=wayland
export GDK_BACKEND=wayland
clear
exec cage -s -d -- python3 "$DATA/lib/forever-boot.py"
EOF
chmod 755 "$ROOT/usr/local/bin/forever-session"

echo "==> initramfs"
chroot "$ROOT" mkinitcpio -p linux

echo "==> squashfs"
mkdir -p "$TOOLS/src" "$TOOLS/out"
mountpoint -q "$TOOLS/src" || mount --bind "$ROOT" "$TOOLS/src"
mountpoint -q "$TOOLS/out" || mount --bind "$BASE" "$TOOLS/out"
cp "$ROOT/boot/vmlinuz-linux" "$ROOT/boot/initramfs-linux.img" "$BASE/"
rm -f "$BASE/airootfs.sfs"
chroot "$TOOLS" mksquashfs /src /out/airootfs.sfs -comp zstd -Xcompression-level 15 -b 1M \
    -noappend -no-progress -wildcards -e 'proc/*' 'sys/*' 'dev/*' 'run/*' 'tmp/*' 'boot/*' \
    'var/cache/pacman/pkg/*' 'etc/resolv.conf'
date -Iseconds > "$BASE/build-date"
ls -la "$BASE"
echo "==> Fertig: $BASE"
