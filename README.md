# Forever für Linux

Linux-Frontend für die Inhalte von **Amiga Forever** und **C64 Forever** (Version 11 Plus):
Die Titel laufen mit nativen Linux-Emulatoren, bedient über eine Oberfläche im Stil des
Amiga-Forever-Players (Skin „Color Tiles“).

> **Inoffizielles Projekt.** Nicht mit Cloanto verbunden. „Amiga Forever“, „C64 Forever“ und
> „RetroPlatform“ sind Marken von Cloanto. Dieses Repository enthält **keine** Spiele, ROMs,
> Workbench-Dateien, Handbücher oder Grafiken von Cloanto. Du brauchst eine eigene, rechtmäßig
> erworbene Kopie von Amiga Forever und/oder C64 Forever (die Windows-Installer `.msi`).

| Plattform | Emulator | Titel (Plus-Edition) |
|-----------|----------|-------|
| Amiga (A500 … A4000, CD32, CDTV, AROS) | FS-UAE | 96 Spiele, 111 Demos, 15 Systeme |
| C64, C128, VIC-20, Plus/4, C16, PET, CBM-II, MAX | VICE | 101 Spiele, 104 Demos, 17 Systeme, 2 Anwendungen |

Benötigt: `python3`, `python-pyqt6`, `fs-uae`, `vice` und zum Übernehmen der Inhalte
`msitools` (`msiextract`) **oder** `wine`. Für den Image Builder zusätzlich `util-linux`
(unshare) und Internet für den einmaligen Bau des Basissystems.

![Oberfläche vor dem Import, noch ohne Titel](docs/img/screenshot.png)

## Eigene Inhalte übernehmen

Einmalig die eigenen Installer importieren (nichts wird installiert, die `.msi` wird nur
entpackt):

    bin/forever.py import amiga-forever-11-plus-setup.msi c64-forever-11-plus-setup.msi

Alternativ im Player: *Datei → Amiga/C64 Forever übernehmen (.msi)*. Statt der `.msi` geht
auch ein Ordner mit einer bestehenden Installation (z. B. `~/.wine/drive_c` oder ein
eingehängtes Windows-Laufwerk). Übernommen werden Titel, Workbench-Disks/-HDFs, ROMs, Galerie,
Handbuch (`*.chm`) und der Skin „Color Tiles“. Ziel ist `data/` im Projektordner, abweichend per
Umgebungsvariable `FOREVER_DATA`. `data/` steht in `.gitignore`.

Die Produktlogos sind nicht in der `.msi` enthalten. Wer sie haben möchte, legt sie selbst als
`data/skin/brand/{logo-af,logo-c64f,icon-af,icon-c64f}.png` ab; sonst steht dort der Name als Text.

## Starten

    ./amiga-forever.sh        # Player Amiga Forever
    ./c64-forever.sh          # Player C64 Forever
    ./install-desktop.sh      # Startmenü-Einträge + .rp9 per Doppelklick (--uninstall)

**Im Player:** Doppelklick/Enter startet, *Bearbeiten* (Stift) öffnet den RP9-Editor, Sterne
anklicken = eigene Bewertung, Strg+D = Favorit. *Ansicht* wechselt Amiga/C64 und Hell/Dunkel,
*Extras → Optionen* ändert die Farbe und importiert eine `rom.key`.

## Bootfähige Images (Image Builder)

*Datei → Image Builder* (Strg+B) – Nachbau des Image Builders von Amiga Forever. Statt
Knoppix 2008 + E-UAE steckt ein aktuelles Linux mit FS-UAE/VICE darin. Das Image ist eine
Hybrid-ISO für **USB-Stick oder DVD**, bootet per **BIOS und UEFI** und startet
**ohne jede Eingabe** direkt in die Emulation:

- **Titel aus der Bibliothek:** 1 Titel → startet sofort; mehrere → Vollbild-Auswahl mit
  Vorschaubildern (Pfeiltasten + Enter oder Maus).
- **Eigene Medien:** Festplatten-Image (HDF) und/oder Disketten (ADF, bis zu 4 Laufwerke,
  weitere zum Wechseln), wahlweise mit Workbench-Boot, Kickstart, CPU, RAM, JIT. Für den C64:
  D64/T64/PRG/CRT.
- **Nach dem Beenden:** Titel neu starten, zurück zur Auswahl, PC aus- oder neu starten.
- Tastaturlayout, Bootmenü-Wartezeit und Kernel-Parameter (z. B. `nomodeset`) einstellbar.

Beim ersten Mal wird das Basissystem gebaut (Button im Dialog oder `bin/forever.py iso base`,
ca. 1 GB Download, ohne root-Rechte). Danach dauert jedes Image nur Sekunden.
„In QEMU testen“ bootet das Image direkt in einer VM.

Auf den Stick schreiben (**löscht den Stick**, `sdX` mit `lsblk` prüfen):

    sudo dd if=AmigaForever.iso of=/dev/sdX bs=4M status=progress oflag=sync

Im BIOS/UEFI vom Stick booten; **Secure Boot muss aus** sein. Im GRUB-Menü gibt es zusätzlich
einen Grafik-Kompatibilitätsmodus und „komplett in den RAM laden“ (Stick danach abziehbar).
Spielstände und HDF-Änderungen liegen im RAM und sind nach dem Ausschalten weg.

Bedienung im gebooteten System: **FS-UAE** `F12` = Menü (Disketten wechseln, Beenden),
**VICE** `Alt+X` = Beenden, `Alt+D` = Vollbild an/aus (zeigt das Menü), `Alt+N` = nächste Diskette.

Per Kommandozeile:

    bin/forever.py iso build -o spiele.iso --name "Meine Spiele" data/amiga/titles/Games/*.rp9
    bin/forever.py iso custom -o wb.iso --system a-1200 --rom 310 --fast 8192 meine.hdf
    bin/forever.py iso custom -o spiel.iso --system a-500 --rom 130 disk1.adf disk2.adf
    bin/forever.py iso custom -o c64.iso --system c-64 spiel.d64
    bin/forever.py iso build ... --debug   # Journal auf serielle Konsole (Fehlersuche)

## Native Programme aus Amiga-Spielen

*Titel → Als natives Programm bauen* übersetzt ein Spiel von 68000-Code nach C und packt es in **eine Linux-Programmdatei**, die
weder Emulator noch Kickstart braucht. F12 öffnet darin die Einstellungen (Steuerung, Bild, Diskettenwechsel).

Dafür wird das getrennte Werkzeug [amidecomp](https://github.com/bonbon08/amiga-decomp) gebraucht, dazu `gcc`, `cmake` und SDL 2. Gesucht wird es
in `$AMIDECOMP`, in der gemerkten Auswahl und im `PATH`. Zum Lernen startet das Spiel einmal im Fenster: möglichst viel spielen, dann schließen.
Weitere Durchgänge ergänzen das Gelernte.

    bin/forever.py native data/amiga/titles/Games/spiel.rp9 -o spiel
    bin/forever.py native disk1.adf disk2.adf -o spiel     # auch .adz und SuperCard-Pro-Abtastungen (.scp)
    bin/forever.py native --aga disk1.adf -o spiel         # AGA-Spiel, läuft im Interpreter

**Nicht jedes Spiel läuft.** Gute Aussichten haben Spiele mit eigenem Lader. AmigaDOS ist nur teilweise nachgebaut: Mehrere damit getestete Spiele laufen,
andere bleiben vielleicht hängen. Was von Festplatte oder CD startet, geht nicht. Das fertige Programm enthält das Spiel und darf nicht weitergegeben werden.

## RP9-Toolbox

*Datei → RP9-Toolbox* (Strg+T): Disk-Images konvertieren, Pakete prüfen (auch die ganze
Bibliothek), Infos/Manifest anzeigen, entpacken. *Datei → Neuer Titel* (Strg+N) bzw.
*Bearbeiten* öffnet den Editor (Allgemein, System inkl. Kickstart/CPU/RAM/Workbench-Boot,
Medien in Laufwerksreihenfolge, Vorschaubild, Hilfetext, Manifest-XML). Eigene Titel landen
unter „Eigene Titel“ (`data/amiga/titles/User`, `data/c64/titles/User`). Beim ersten Bearbeiten eines
Original-Titels wird eine Sicherung in `~/.local/share/forever-linux/backup/` angelegt.

    bin/forever.py rp9 convert spiel.adf
    bin/forever.py rp9 create -o x.rp9 --title "Spiel" --system a-1200 --rom 310 d1.adf d2.adf
    bin/forever.py rp9 edit x.rp9 --year 1992 --add d3.adf --remove alt.adf
    bin/forever.py rp9 check data/amiga/titles/*/*.rp9
    bin/forever.py rp9 info x.rp9
    bin/forever.py rp9 extract x.rp9 ziel/

## Kickstart-ROMs

Die Amiga-ROMs im Paket sind von Cloanto verschlüsselt. Gesucht wird (gleiche Dateinamen) in
`data/amiga/kickstarts/`, im FS-UAE-Kickstarts-Ordner (z. B. `~/Dokumente/FS-UAE/Kickstarts`)
und in `data/amiga/shared/rom/`. Alternativ `bin/forever.py roms /pfad/rom.key`.
Fehlt ein ROM, wird das freie AROS-ROM verwendet. Der Image Builder kopiert nur die
benötigten Kickstarts auf das Image.

## Verzeichnisse

| Pfad | Inhalt |
|------|--------|
| `data/amiga/`, `data/c64/` | Importierte Titel, Workbench-Disks/-HDFs, ROMs, Galerie, Handbuch (nicht im Repo) |
| `data/skin/` | Importierter Skin „Color Tiles“ (nicht im Repo) |
| `forever/` | Programmcode (Kern, Import, RP9-Toolbox, native Programme, Image Builder, GUI) |
| `iso/build-base.sh` | Bau des Basis-Livesystems; `--clean` löscht es (Paketcache bleibt) |
| `iso/work/` | Basissystem (~0,9 GB) + Bauverzeichnisse (~2,5 GB) + Paketcache (~0,7 GB) |
| `~/.local/share/forever-linux/` | Arbeitskopien der Titel (Spielstände), Sicherungen |
| `~/.local/share/forever-linux/native/` | Gelerntes und fertige native Programme |
| `~/.config/forever-linux/` | Favoriten, Bewertungen, Farbe/Theme |

## Nicht übernommen

- Der Cloanto RetroPlatform Player selbst (Windows, Closed Source) – die Oberfläche hier ist
  ein Nachbau, Bedienung und Funktionen orientieren sich am Original.
- Videos (verweisen auf die nicht enthaltene Amiga-Forever-DVD).
- Amiga 4000 PPC (PowerPC), Walker Prototype (Verzeichnisse fehlen im Plus-Paket).
- Drucker- und Modememulation, Host-Maus-Integration, Savestates aus der Player-Toolbar.
- Persistente Speicherung auf dem Boot-Stick (Änderungen liegen im RAM).

## Rechtliches

Der Programmcode in diesem Repository steht unter der GPL-3.0 (siehe `LICENSE`). Alle Inhalte, die
`forever.py import` aus den Installern übernimmt, bleiben Eigentum von Cloanto bzw. der
jeweiligen Rechteinhaber und unterliegen deren Lizenz. Sie dürfen nicht weitergegeben werden –
das gilt auch für damit gebaute bootfähige Images.
