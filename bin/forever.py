#!/usr/bin/env python3
"""Amiga Forever / C64 Forever fuer Linux.

  forever.py import <setup.msi|ordner>  Inhalte aus dem eigenen Amiga/C64 Forever uebernehmen
  forever.py gui [amiga|c64]           Player-Oberflaeche
  forever.py run <titel.rp9>           Titel starten (--dry-run: nur anzeigen)
  forever.py list [amiga|c64]          Titel auflisten
  forever.py menu [amiga|c64]          einfache Titelauswahl (zenity)
  forever.py roms [rom.key]            Kickstarts mit rom.key entschluesseln

  RP9-Toolbox:
  forever.py rp9 info <x.rp9>
  forever.py rp9 check <x.rp9>...
  forever.py rp9 extract <x.rp9> [ziel]
  forever.py rp9 convert <image> [--system a-1200] [--title T] [-o x.rp9]
  forever.py rp9 create -o x.rp9 --title T --system a-1200 [--rom 310|datei.rom]
                 [--workbench 311] [--cpu 68020] [--jit] [--chip KB] [--fast KB] [--z3 KB]
                 [--year J] [--publisher P] [--genre G] [--preview bild.png] medien...
  forever.py rp9 edit <x.rp9> [--title T] [--year J] ... [--add datei] [--remove name]

  Native Programme (braucht amidecomp):
  forever.py native <titel.rp9 | disk1.adf disk2.adf ...> [-o datei] [--aga]
                 Spiel nach C uebersetzen und als eigenstaendiges Linux-Programm bauen

  Bootfaehige Images:
  forever.py iso base                  Basis-Livesystem bauen (einmalig, ~1 GB Download)
  forever.py iso build -o x.iso [--platform amiga|c64] [--name N] [--label L]
                 [--on-exit restart|menu|poweroff|reboot] [--keymap de] titel.rp9...
  forever.py iso custom -o x.iso --system a-1200 [--rom 310] [--title T] hdf/adf/d64...
"""
import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from forever import core, rp9tool, imagebuilder, importer, native  # noqa: E402


def notify(msg):
    print(msg, file=sys.stderr)
    if shutil.which("notify-send") and (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        subprocess.Popen(["notify-send", "Forever", msg], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run(rp9, dry=False):
    t = core.Title(rp9)
    try:
        cmd, warn = core.command_for(t)
    except ValueError as e:
        sys.exit(str(e))
    if warn:
        notify(warn)
    print(core.shell_join(cmd), flush=True)
    if not dry:
        os.chdir(t.workdir())
        os.execvp(cmd[0], cmd)


def menu(platform):
    if not shutil.which("zenity"):
        sys.exit("zenity wird fuer das Menue benoetigt (pacman -S zenity).")
    titles = core.scan(platform)
    rows = []
    for i, t in enumerate(titles):
        rows += [str(i), t.category, t.title, t.year, t.publisher, t.genre]
    gallery = core.DATA / platform / "gallery"
    rows += ["gallery", "Galerie", "Bilder, PDFs & Audio oeffnen", "", "", ""]
    name = "Amiga Forever" if platform == "amiga" else "C64 Forever"
    while True:
        r = subprocess.run(
            ["zenity", "--list", f"--title={name}", "--width=1000", "--height=700",
             "--text=Titel auswaehlen:", "--hide-column=1", "--print-column=1",
             "--column=id", "--column=Kategorie", "--column=Titel", "--column=Jahr",
             "--column=Herausgeber", "--column=Genre", *rows],
            capture_output=True, text=True)
        sel = r.stdout.strip().split("|")[0]
        if r.returncode != 0 or not sel:
            return
        if sel == "gallery":
            subprocess.Popen(["xdg-open", str(gallery)])
            continue
        subprocess.run([sys.executable, __file__, "run", str(titles[int(sel)].path)])


# --------------------------------------------------------------------------
# RP9-Toolbox
# --------------------------------------------------------------------------

def _rom_arg(rom):
    """'310' -> Versionskennung, 'x.rom' -> Dateiname."""
    return rom if rom is None or rom.endswith(".rom") or "/" not in rom else Path(rom).name


def add_title_args(p, media=True):
    p.add_argument("--title")
    p.add_argument("--system", help="z.B. a-500, a-1200, a-4000, c-64, c-128 (Standard aus Dateityp)")
    p.add_argument("--rom", help="Kickstart-Version (130, 204, 310, 3x0 ...) oder ROM-Dateiname")
    p.add_argument("--workbench", help="Von Workbench booten: 134/204/310 (ADF) oder 135/211/311 (HDF)")
    p.add_argument("--cpu")
    p.add_argument("--jit", action="store_true")
    p.add_argument("--chip", type=int, default=0, help="KB")
    p.add_argument("--fast", type=int, default=0, help="KB (max. 8192)")
    p.add_argument("--z3", type=int, default=0, help="KB")
    p.add_argument("--year", default="")
    p.add_argument("--publisher", default="")
    p.add_argument("--genre", default="")
    p.add_argument("--type", default="game", choices=rp9tool.TYPES)
    p.add_argument("--preview")
    if media:
        p.add_argument("media", nargs="+")


def workbench_boot(wb):
    if not wb:
        return None
    return ("hdf", wb) if wb in ("135", "211", "311") else ("adf", wb)


def create_from_args(a, out):
    media = [Path(m) for m in a.media]
    kinds = {rp9tool.media_kind(m) for m in media}
    if None in kinds:
        sys.exit("Unbekannter Dateityp: " + ", ".join(str(m) for m in media if not rp9tool.media_kind(m)))
    platform = next(iter(kinds))[0]
    system = a.system or ("c-64" if platform == "c64" else
                          "a-1200" if any(k[1] == "harddrive" for k in kinds) else "a-500")
    return rp9tool.create(out, title=a.title or media[0].stem, system=system, media=media,
                          systemrom=_rom_arg(a.rom), boot=workbench_boot(a.workbench), cpu=a.cpu,
                          jit=a.jit, chip=a.chip, fast=a.fast, z3=a.z3, year=a.year,
                          publisher=a.publisher, genre=a.genre, kind=a.type, preview=a.preview)


def cmd_rp9(argv):
    ap = argparse.ArgumentParser(prog="forever.py rp9")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("info"); p.add_argument("rp9")
    p = sub.add_parser("check"); p.add_argument("rp9", nargs="+")
    p = sub.add_parser("extract"); p.add_argument("rp9"); p.add_argument("dest", nargs="?")
    p = sub.add_parser("convert"); p.add_argument("image"); p.add_argument("--system")
    p.add_argument("--title"); p.add_argument("-o", "--output")
    p = sub.add_parser("create"); p.add_argument("-o", "--output", required=True); add_title_args(p)
    p = sub.add_parser("edit"); p.add_argument("rp9"); p.add_argument("-o", "--output")
    for f in ("title", "year", "publisher", "genre", "type", "system", "rom"):
        p.add_argument(f"--{f}")
    p.add_argument("--add", action="append", default=[])
    p.add_argument("--remove", action="append", default=[])
    a = ap.parse_args(argv)

    if a.cmd == "info":
        i = rp9tool.info(a.rp9)
        for k, v in i.items():
            if k == "files":
                print("files:")
                for n, s in v:
                    print(f"  {s:>12,}  {n}")
            elif k == "media":
                print("media:")
                for tag, name, attrs in v:
                    print(f"  {tag:10} {name} {attrs if attrs else ''}")
            else:
                print(f"{k}: {v}")
    elif a.cmd == "check":
        bad = 0
        for f in a.rp9:
            res = rp9tool.validate(f)
            for level, msg in res:
                print(f"{level.upper():8} {Path(f).name}: {msg}")
            bad += any(l == "fehler" for l, _ in res)
        sys.exit(1 if bad else 0)
    elif a.cmd == "extract":
        dest = a.dest or Path(a.rp9).with_suffix("")
        print(rp9tool.extract(a.rp9, dest))
    elif a.cmd == "convert":
        print(rp9tool.convert(a.image, a.output, a.system, a.title))
    elif a.cmd == "create":
        print(create_from_args(a, a.output))
    elif a.cmd == "edit":
        m = rp9tool.Manifest.from_rp9(a.rp9)
        for f in ("title", "year", "publisher", "genre", "type"):
            if getattr(a, f) is not None:
                m.set(f, getattr(a, f))
        if a.system:
            m.system = a.system
        if a.rom is not None:
            m.set("systemrom", _rom_arg(a.rom))
        add = {}
        items = m.media()
        for f in a.add:
            f = Path(f)
            add[f.name] = f
            kind = rp9tool.media_kind(f)
            if kind:
                items.append((kind[1], f.name, {}))
        items = [i for i in items if i[1] not in a.remove]
        m.set_media(items)
        print(rp9tool.edit(a.rp9, a.output, manifest=m, add=add, remove=a.remove))


# --------------------------------------------------------------------------
# Images
# --------------------------------------------------------------------------

def cmd_iso(argv):
    ap = argparse.ArgumentParser(prog="forever.py iso")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("base")
    sub.add_parser("status")
    for name in ("build", "custom"):
        p = sub.add_parser(name)
        p.add_argument("-o", "--output", required=True)
        p.add_argument("--name")
        p.add_argument("--label")
        p.add_argument("--on-exit", default="restart", choices=list(imagebuilder.ON_EXIT))
        p.add_argument("--keymap", default="de")
        p.add_argument("--timeout", type=int, default=2)
        p.add_argument("--kernel-args", default="")
        p.add_argument("--debug", action="store_true", help="Journal auf serielle Konsole (Fehlersuche)")
        if name == "build":
            p.add_argument("--platform", choices=["amiga", "c64"])
            p.add_argument("titles", nargs="+")
        else:
            add_title_args(p)
    a = ap.parse_args(argv)

    if a.cmd == "base":
        os.execv(str(core.BASE / "iso" / "build-base.sh"), ["build-base.sh"])
    if a.cmd == "status":
        i = imagebuilder.base_info()
        print(f"Basissystem: {i['size'] / 2**20:.0f} MiB, gebaut {i['date']}" if i else
              "Basissystem fehlt: forever.py iso base")
        return
    with tempfile.TemporaryDirectory(dir=imagebuilder.WORK if imagebuilder.WORK.is_dir() else None) as tmp:
        if a.cmd == "custom":
            titles = [create_from_args(a, Path(tmp) / "custom.rp9")]
        else:
            titles = [Path(t) for t in a.titles]
        first = core.Title(titles[0])
        platform = getattr(a, "platform", None) or first.platform
        spec = imagebuilder.ImageSpec(
            platform=platform, titles=titles, output=Path(a.output),
            name=a.name or (first.title if len(titles) == 1 else
                            "Amiga Forever" if platform == "amiga" else "C64 Forever"),
            label=a.label or ("AMIGAFOREVER" if platform == "amiga" else "C64FOREVER"),
            on_exit=a.on_exit, keymap=a.keymap, boot_timeout=a.timeout,
            kernel_args=a.kernel_args, debug=a.debug)
        imagebuilder.build(spec)


def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print(__doc__)
        return
    cmd, rest = argv[1], argv[2:]
    if cmd == "import":
        if not rest:
            sys.exit("Aufruf: forever.py import amiga-forever-11-plus-setup.msi [c64-forever-...msi]")
        try:
            for src in rest:
                importer.import_source(src)
        except (RuntimeError, subprocess.CalledProcessError) as e:
            sys.exit(f"Import fehlgeschlagen: {e}")
        return
    if cmd in ("gui", "menu", "list") and not any((core.DATA / p / "titles").is_dir() for p in ("amiga", "c64")):
        print(f"Keine Inhalte in {core.DATA}. Zuerst die eigenen Installer importieren:\n"
              "  bin/forever.py import amiga-forever-11-plus-setup.msi c64-forever-11-plus-setup.msi",
              file=sys.stderr)
        if cmd != "gui":
            sys.exit(1)
    if cmd == "run":
        run(rest[0], dry="--dry-run" in rest)
    elif cmd == "gui":
        from forever import gui
        gui.main(rest[0] if rest else "amiga")
    elif cmd == "menu":
        menu(rest[0] if rest else "amiga")
    elif cmd == "list":
        for t in core.scan(rest[0] if rest else "amiga"):
            print(f"{t.category:12} {t.system:10} {t.title} ({t.year})")
    elif cmd == "roms":
        env = core.desktop_env()
        key = core.find_rom_key(env, rest[0] if rest else None)
        if not key:
            sys.exit("rom.key nicht gefunden. Aufruf: forever.py roms /pfad/zu/rom.key")
        print(f"{core.decrypt_roms(env, key)} ROMs nach {env.kickstarts} geschrieben.")
    elif cmd == "rp9":
        cmd_rp9(rest)
    elif cmd == "native":
        native.main(rest)
    elif cmd == "iso":
        cmd_iso(rest)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv)
