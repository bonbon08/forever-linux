# Forever for Linux

[Deutsch](README.md) | **English**

Linux front end for the contents of **Amiga Forever** and **C64 Forever** (version 11 Plus). The titles run in native
Linux emulators and are controlled through an interface in the style of the Amiga Forever player ("Color Tiles" skin).

> **Unofficial project.** Not affiliated with Cloanto. "Amiga Forever", "C64 Forever" and "RetroPlatform" are trademarks
> of Cloanto. This repository contains **no** games, ROMs, Workbench files, manuals or graphics from Cloanto. You need your
> own, legally purchased copy of Amiga Forever and/or C64 Forever (the Windows `.msi` installers).

| Platform | Emulator | Titles (Plus edition) |
|-----------|----------|-------|
| Amiga (A500 … A4000, CD32, CDTV, AROS) | FS-UAE | 96 games, 111 demos, 15 systems |
| C64, C128, VIC-20, Plus/4, C16, PET, CBM-II, MAX | VICE | 101 games, 104 demos, 17 systems, 2 applications |

Requires `python3`, `python-pyqt6`, `fs-uae`, `vice` and, for importing the contents, `msitools` (`msiextract`) **or**
`wine`. The Image Builder also needs `util-linux` (unshare) and an internet connection for the one-time build of the base system.

The interface is in German; menu names below are given as they appear.

![The interface before importing any titles](docs/img/screenshot.png)

## Importing your own contents

Import your installers once (nothing is installed, the `.msi` is only unpacked):

    bin/forever.py import amiga-forever-11-plus-setup.msi c64-forever-11-plus-setup.msi

Or in the player: *Datei → Amiga/C64 Forever übernehmen (.msi)*. Instead of the `.msi` you can also use a folder with an
existing installation (e.g. `~/.wine/drive_c` or a mounted Windows drive). Titles, Workbench disks/HDFs, ROMs, gallery,
manual (`*.chm`) and the "Color Tiles" skin are imported. The destination is `data/` in the project folder, or the path in
the environment variable `FOREVER_DATA`. `data/` is listed in `.gitignore`.

The product logos are not contained in the `.msi`. If you want them, place them yourself as
`data/skin/brand/{logo-af,logo-c64f,icon-af,icon-c64f}.png`; otherwise the name is shown as text.

## Starting

    ./amiga-forever.sh        # Amiga Forever player
    ./c64-forever.sh          # C64 Forever player
    ./install-desktop.sh      # menu entries + open .rp9 by double-click (--uninstall)

**In the player:** double-click/Enter starts a title, *Bearbeiten* (pencil) opens the RP9 editor, clicking the stars sets
your own rating, Ctrl+D marks a favourite. *Ansicht* switches between Amiga/C64 and light/dark,
*Extras → Optionen* changes the colour and imports a `rom.key`.

## Bootable images (Image Builder)

*Datei → Image Builder* (Ctrl+B) recreates the Image Builder of Amiga Forever, with a current Linux and FS-UAE/VICE instead
of Knoppix 2008 + E-UAE. The image is a hybrid ISO for **USB stick or DVD**, boots via **BIOS and UEFI** and starts straight
into the emulation **without any input**:

- **Titles from the library:** 1 title starts immediately; several give a full-screen selection with preview pictures
  (arrow keys + Enter, or mouse).
- **Your own media:** hard disk image (HDF) and/or floppies (ADF, up to 4 drives, more for swapping), optionally with
  Workbench boot, Kickstart, CPU, RAM and JIT. For the C64: D64/T64/PRG/CRT.
- **After quitting:** restart the title, go back to the selection, shut down or reboot the PC.
- Keyboard layout, boot menu timeout and kernel parameters (e.g. `nomodeset`) can be set.

The first time, the base system is built (button in the dialog or `bin/forever.py iso base`, about 1 GB download, no root
rights). After that, each image takes only seconds. "In QEMU testen" boots the image directly in a VM.

Write it to the stick (**this erases the stick**; check `sdX` with `lsblk`):

    sudo dd if=AmigaForever.iso of=/dev/sdX bs=4M status=progress oflag=sync

Boot from the stick in the BIOS/UEFI; **Secure Boot must be off**. The GRUB menu also offers a graphics compatibility mode
and loading everything into RAM (the stick can then be removed). Saved games and HDF changes are kept in RAM and are lost
after shutdown.

Controls in the booted system: **FS-UAE** `F12` = menu (swap floppies, quit), **VICE** `Alt+X` = quit, `Alt+D` = full screen
on/off (shows the menu), `Alt+N` = next floppy.

On the command line:

    bin/forever.py iso build -o games.iso --name "My Games" data/amiga/titles/Games/*.rp9
    bin/forever.py iso custom -o wb.iso --system a-1200 --rom 310 --fast 8192 my.hdf
    bin/forever.py iso custom -o game.iso --system a-500 --rom 130 disk1.adf disk2.adf
    bin/forever.py iso custom -o c64.iso --system c-64 game.d64
    bin/forever.py iso build ... --debug   # journal on the serial console (troubleshooting)

## Native programs from Amiga games

*Titel → Als natives Programm bauen* translates a game from 68000 code to C and packs it into **a single Linux program file** that needs
neither an emulator nor a Kickstart. F12 opens its settings (controls, picture, swapping disks).

This requires the separate tool [amidecomp](https://github.com/bonbon08/amiga-decomp) as well as `gcc`, `cmake` and SDL 2. It is looked up in
`$AMIDECOMP`, in the remembered choice and in the `PATH`. The game starts once in a window so the tool can learn: play as much as you can, then close it.
Further passes add to what was learned.

    bin/forever.py native data/amiga/titles/Games/game.rp9 -o game
    bin/forever.py native disk1.adf disk2.adf -o game      # also .adz and SuperCard Pro dumps (.scp)
    bin/forever.py native --aga disk1.adf -o game          # AGA game, runs in the interpreter

**Not every game runs.** Games with their own loader have good chances. AmigaDOS is only partly recreated: several games tested with it
run, others may hang. Anything that starts from hard disk or CD will not work. The finished program contains the game and must not be passed on.

## RP9 toolbox

*Datei → RP9-Toolbox* (Ctrl+T) converts disk images, checks packages (or the whole library), shows info/manifest and unpacks.
*Datei → Neuer Titel* (Ctrl+N) or *Bearbeiten* opens the editor (general, system including Kickstart/CPU/RAM/Workbench boot,
media in drive order, preview picture, help text, manifest XML). Your own titles are stored in `data/amiga/titles/User` and
`data/c64/titles/User`. When an original title is edited for the first time, a backup is created in
`~/.local/share/forever-linux/backup/`.

    bin/forever.py rp9 convert game.adf
    bin/forever.py rp9 create -o x.rp9 --title "Game" --system a-1200 --rom 310 d1.adf d2.adf
    bin/forever.py rp9 edit x.rp9 --year 1992 --add d3.adf --remove old.adf
    bin/forever.py rp9 check data/amiga/titles/*/*.rp9
    bin/forever.py rp9 info x.rp9
    bin/forever.py rp9 extract x.rp9 target/

## Kickstart ROMs

The Amiga ROMs in the package are encrypted by Cloanto. ROMs are looked up (by the same file names) in
`data/amiga/kickstarts/`, in the FS-UAE Kickstarts folder (e.g. `~/Documents/FS-UAE/Kickstarts`) and in
`data/amiga/shared/rom/`. Alternatively use `bin/forever.py roms /path/rom.key`. If a ROM is missing, the free AROS ROM is
used. The Image Builder only copies the Kickstarts that are needed to the image.

## Directories

| Path | Contents |
|------|--------|
| `data/amiga/`, `data/c64/` | imported titles, Workbench disks/HDFs, ROMs, gallery, manual (not in the repository) |
| `data/skin/` | imported "Color Tiles" skin (not in the repository) |
| `forever/` | program code (core, import, RP9 toolbox, native programs, Image Builder, GUI) |
| `iso/build-base.sh` | builds the base live system; `--clean` deletes it (the package cache is kept) |
| `iso/work/` | base system (~0.9 GB) + build directories (~2.5 GB) + package cache (~0.7 GB) |
| `~/.local/share/forever-linux/` | working copies of the titles (saved games), backups |
| `~/.local/share/forever-linux/native/` | what was learned, and finished native programs |
| `~/.config/forever-linux/` | favourites, ratings, colour/theme |

## Not included

- The Cloanto RetroPlatform Player itself (Windows, closed source). This interface is a recreation whose controls and
  features follow the original.
- Videos (they refer to the Amiga Forever DVD, which is not included).
- Amiga 4000 PPC (PowerPC), Walker Prototype (directories missing from the Plus package).
- Printer and modem emulation, host mouse integration, save states from the player toolbar.
- Persistent storage on the boot stick (changes are kept in RAM).

## Legal

The program code in this repository is licensed under GPL-3.0 (see `LICENSE`). All contents that `forever.py import` takes
from the installers remain the property of Cloanto or the respective rights holders and are subject to their license. They
may not be passed on, and this also applies to bootable images built with them.
