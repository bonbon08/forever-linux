"""Inhalte aus den eigenen Installern von Amiga Forever / C64 Forever uebernehmen.

Das Projekt enthaelt keine Cloanto-Daten. Titel, ROMs, Workbench-Dateien, Handbuch,
Galerie und Skin-Grafiken kommen ausschliesslich aus der .msi (oder einer bestehenden
Windows-/Wine-Installation) des Anwenders und landen in core.DATA.
"""
import os
import shutil
import subprocess
import tempfile
import zipfile
from pathlib import Path

from .core import DATA

# Plattform -> (Programmordner, Datenordner unter "Oeffentliche Dokumente")
PRODUCTS = {"amiga": ("Amiga Forever", "Amiga Files"), "c64": ("C64 Forever", "CBM Files")}
SKIN_FILE = "ColorTiles.rp-skin"
SKIP_TITLES = {"gallery", "videos"}     # Videos verweisen auf die DVD, Galerie liegt separat


def _walk_dirs(root, max_depth=8):
    root = Path(root)
    base = len(root.parts)
    for d, subdirs, _files in os.walk(root):
        if len(Path(d).parts) - base >= max_depth:
            subdirs.clear()
        yield Path(d), {s.lower() for s in subdirs}


def _find(root, names, *children):
    names = {n.lower() for n in names}
    for d, subs in _walk_dirs(root):
        if d.name.lower() in names and all(c.lower() in subs for c in children):
            return d
    return None


def _child(d, name):
    for c in d.iterdir():
        if c.name.lower() == name.lower():
            return c
    return None


def extract_msi(msi, dest, log=print):
    """Administrative Installation (nur entpacken, keine Registry). msitools oder Wine."""
    msi, dest = Path(msi).resolve(), Path(dest)
    if shutil.which("msiextract"):
        log(f"Entpacke {msi.name} mit msiextract ...")
        subprocess.run(["msiextract", "-C", str(dest), str(msi)], check=True, stdout=subprocess.DEVNULL)
        return dest
    if not shutil.which("wine"):
        raise RuntimeError("Zum Entpacken der .msi wird 'msitools' (msiextract) oder 'wine' benoetigt.")
    log(f"Entpacke {msi.name} mit Wine (msiexec /a) ...")
    prefix = dest / "wineprefix"
    env = dict(os.environ, WINEPREFIX=str(prefix), WINEDEBUG="-all",
               WINEDLLOVERRIDES="winemenubuilder.exe=d;mscoree,mshtml=")
    winpath = "Z:" + str(msi).replace("/", "\\")
    subprocess.run(["wine", "msiexec", "/a", winpath, "/qn", r"TARGETDIR=C:\forever-msi"],
                   env=env, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    subprocess.run(["wineserver", "-k"], env=env, check=False, stderr=subprocess.DEVNULL)
    out = prefix / "drive_c" / "forever-msi"
    if not out.is_dir():
        raise RuntimeError(f"msiexec hat nichts entpackt ({msi.name}).")
    return out


def _copy(src, dst, move):
    dst.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        if move and not dst.exists():
            shutil.move(str(src), str(dst))
        else:
            shutil.copytree(src, dst, dirs_exist_ok=True)
    else:
        (shutil.move if move else shutil.copy2)(str(src), str(dst))


def import_tree(root, data=DATA, move=False, log=print):
    """Sucht unter root nach Amiga-/C64-Forever-Inhalten und uebernimmt sie. Gibt die Plattformen zurueck."""
    root, data = Path(root), Path(data)
    found = []
    for platform, (prog, files) in PRODUCTS.items():
        lib = _find(root, (prog, files), "Titles", "Shared")
        if lib is None:
            continue
        log(f"{prog}: {lib}")
        target = data / platform
        _copy(_child(lib, "Shared"), target / "shared", move)
        n = 0
        for cat in sorted(_child(lib, "Titles").iterdir()):
            if cat.is_dir() and cat.name.lower() not in SKIP_TITLES:
                _copy(cat, target / "titles" / cat.name, move)
                n += sum(1 for _ in (target / "titles" / cat.name).rglob("*.rp9"))
        log(f"  {n} Titel")
        app = _find(root, (prog,), "Player") or lib
        for name, dst in (("Gallery", "gallery"), ("Documentation", "docs")):
            src = _child(app, name)
            if src is not None:
                _copy(src, target / dst, move)
        skins = _child(app, "Player")
        skins = _child(skins, "Skins") if skins is not None else None
        skin = _child(skins, SKIN_FILE) if skins is not None else None
        if skin is not None and not (data / "skin" / "skin.xml").exists():
            with zipfile.ZipFile(skin) as z:
                z.extractall(data / "skin")
            log("  Skin 'Color Tiles' uebernommen")
        found.append(platform)
    return found


def import_source(src, data=DATA, log=print):
    """src: .msi-Datei oder Ordner (entpackte .msi, Wine-Prefix, Windows-Laufwerk)."""
    src, data = Path(src).expanduser(), Path(data)
    data.mkdir(parents=True, exist_ok=True)
    if src.is_file() and src.suffix.lower() == ".msi":
        with tempfile.TemporaryDirectory(dir=data, prefix=".import-") as tmp:
            found = import_tree(extract_msi(src, Path(tmp), log), data, move=True, log=log)
    elif src.is_dir():
        found = import_tree(src, data, log=log)
    else:
        raise RuntimeError(f"{src}: weder .msi noch Ordner.")
    if not found:
        raise RuntimeError(f"{src}: keine Inhalte von Amiga Forever oder C64 Forever gefunden.")
    log(f"Fertig: {', '.join(found)} -> {data}")
    return found
