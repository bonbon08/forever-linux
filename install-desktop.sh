#!/bin/sh
# Legt Startmenue-Eintraege an und verknuepft .rp9-Dateien mit dem Launcher.
# Rueckgaengig: ./install-desktop.sh --uninstall
set -e
HERE="$(dirname "$(readlink -f "$0")")"
DATA="${FOREVER_DATA:-$HERE/data}"
APPS="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
MIME="${XDG_DATA_HOME:-$HOME/.local/share}/mime"

if [ "$1" = "--uninstall" ]; then
    rm -f "$APPS/amiga-forever-linux.desktop" "$APPS/c64-forever-linux.desktop" \
          "$APPS/rp9-forever-linux.desktop" "$MIME/packages/rp9-forever-linux.xml"
    update-mime-database "$MIME" 2>/dev/null || true
    update-desktop-database "$APPS" 2>/dev/null || true
    echo "Entfernt."
    exit 0
fi

icon() {   # Logos nur vorhanden, wenn selbst abgelegt (nicht Teil des Projekts)
    if [ -f "$DATA/skin/brand/$1" ]; then echo "$DATA/skin/brand/$1"; else echo applications-games; fi
}

mkdir -p "$APPS" "$MIME/packages"
cat > "$APPS/amiga-forever-linux.desktop" <<D
[Desktop Entry]
Type=Application
Name=Amiga Forever (Linux)
Comment=Amiga-Spiele, Demos und Systeme mit FS-UAE
Exec=python3 "$HERE/bin/forever.py" gui amiga
Icon=$(icon icon-af.png)
Categories=Game;Emulator;
D
cat > "$APPS/c64-forever-linux.desktop" <<D
[Desktop Entry]
Type=Application
Name=C64 Forever (Linux)
Comment=C64-Spiele, Demos und Commodore-Systeme mit VICE
Exec=python3 "$HERE/bin/forever.py" gui c64
Icon=$(icon icon-c64f.png)
Categories=Game;Emulator;
D
cat > "$APPS/rp9-forever-linux.desktop" <<D
[Desktop Entry]
Type=Application
Name=RP9-Titel starten
Exec=python3 "$HERE/bin/forever.py" run %f
Icon=applications-games
MimeType=application/x-rp9;
NoDisplay=true
D
cat > "$MIME/packages/rp9-forever-linux.xml" <<D
<?xml version="1.0" encoding="UTF-8"?>
<mime-info xmlns="http://www.freedesktop.org/standards/shared-mime-info">
  <mime-type type="application/x-rp9">
    <comment>RetroPlatform-Titel (Amiga/C64 Forever)</comment>
    <glob pattern="*.rp9"/>
  </mime-type>
</mime-info>
D
update-mime-database "$MIME" 2>/dev/null || true
update-desktop-database "$APPS" 2>/dev/null || true
xdg-mime default rp9-forever-linux.desktop application/x-rp9 2>/dev/null || true
echo "Installiert: Startmenue-Eintraege + .rp9-Doppelklick."
