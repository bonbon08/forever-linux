"""Amiga-Spiele mit dem externen Werkzeug amidecomp nach C uebersetzen und als Linux-Programm bauen."""
import gzip
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from . import core

URL = "https://github.com/bonbon08/amiga-decomp"
CONFIG = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "forever-linux" / "amidecomp"
DISKS = (".adf", ".adz", ".scp")
AGA_SYSTEMS = ("a-1200", "a-4000", "a-cd32")


class NativeError(RuntimeError):
    pass


def find_tool():
    """amidecomp aus $AMIDECOMP, der gemerkten Einstellung oder dem PATH."""
    saved = CONFIG.read_text().strip() if CONFIG.is_file() else ""
    for name in (os.environ.get("AMIDECOMP"), saved, "amidecomp"):
        tool = shutil.which(os.path.expanduser(name)) if name else None
        if tool:
            return tool
    return None


def remember_tool(path):
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(f"{path}\n")


def sources(paths):
    """(Name, Disketten, AGA) aus einem RP9-Titel oder einzelnen Disk-Images."""
    paths = [Path(p) for p in paths]
    missing = [str(p) for p in paths if not p.is_file()]
    if missing:
        raise NativeError("Datei nicht gefunden: " + ", ".join(missing))
    if paths[0].suffix.lower() != ".rp9":
        name, disks, aga = paths[0].stem, paths, False
    elif len(paths) > 1:
        raise NativeError("Bitte nur einen RP9-Titel auf einmal angeben.")
    else:
        t = core.Title(paths[0])
        if t.platform != "amiga":
            raise NativeError(f"{t.title}: Nur Amiga-Titel lassen sich umwandeln.")
        if t.boot is not None or t.medium_kinds() != {"floppy"}:
            raise NativeError(f"{t.title}: Nur Spiele, die direkt von Diskette starten, lassen sich umwandeln.")
        name, aga = t.title, t.system.startswith(AGA_SYSTEMS)
        disks = [t.embedded(m.text) for m in t.media if m.text]
        if None in disks:
            raise NativeError(f"{t.title}: Eine Diskette liegt nicht im RP9-Paket.")
    bad = [d.name for d in disks if d.suffix.lower() not in DISKS]
    if bad:
        raise NativeError("Nur ADF, ADZ und SCP werden unterstuetzt: " + ", ".join(bad))
    return re.sub(r"[^\w.-]+", "_", name).strip("._") or "spiel", disks, aga


def build(paths, out=None, aga=None, inputs=(), frames=None):
    """Baut das Programm und liefert seinen Pfad. Ohne Eingabeskripte wird zum Lernen im Fenster gespielt."""
    tool = find_tool()
    if not tool:
        raise NativeError(f"amidecomp nicht gefunden. Installation: {URL}\n"
                          "Danach in den PATH legen oder $AMIDECOMP auf das Programm setzen.")
    name, disks, needs_aga = sources(paths)
    aga = needs_aga if aga is None else aga
    root = core.desktop_env().state / "native" / name
    out = Path(out).absolute() if out else root / name
    if out.is_dir():
        raise NativeError(f"{out} ist ein Ordner. Bitte einen Dateinamen angeben.")
    root.mkdir(parents=True, exist_ok=True)
    out.parent.mkdir(parents=True, exist_ok=True)

    def step(text, *args):
        print(f"== {text}", flush=True)
        if subprocess.run([tool, *map(str, args)]).returncode:
            raise NativeError(f"Fehlgeschlagen: {text}")

    with tempfile.TemporaryDirectory() as tmp:
        ready = []
        for i, d in enumerate(disks, 1):
            target = Path(tmp) / str(i) / f"{d.stem}.adf"
            if d.suffix.lower() == ".scp":
                step(f"Rohabtastung {d.name} umwandeln", "flux", d, "-o", target.parent)
                d = target
            elif d.suffix.lower() == ".adz":
                target.parent.mkdir()
                try:
                    target.write_bytes(gzip.decompress(d.read_bytes()))
                except (OSError, EOFError) as e:
                    raise NativeError(f"{d.name} ist keine gueltige ADZ-Datei: {e}") from e
                d = target
            ready.append(d)
        if aga:
            step("AGA-Programm bauen (laeuft im Interpreter)", "aga", *ready, "-o", out)
        else:
            args = [a for i in inputs for a in ("--input", i)] or ["--play"]
            if frames:
                args += ["--frames", frames]
            step("Spielen und dabei lernen, danach uebersetzen" if not inputs else "Lernen und uebersetzen",
                 "port", *ready, "-o", root / "gelernt", *args)
            step("Alles in eine Programmdatei packen", "bundle", *ready, "--learned", root / "gelernt", "-o", out)
    return out


def main(argv):
    import argparse
    ap = argparse.ArgumentParser(prog="forever.py native", description=__doc__)
    ap.add_argument("medien", nargs="+", help="ein RP9-Titel oder die Disketten (ADF, ADZ, SCP) in Reihenfolge")
    ap.add_argument("-o", "--output", help="fertige Programmdatei")
    ap.add_argument("--aga", action=argparse.BooleanOptionalAction, help="AGA-Fassung (Standard: nach System des RP9-Titels)")
    ap.add_argument("--input", action="append", default=[], help="Eingabeskript statt selbst zu spielen (mehrfach moeglich)")
    ap.add_argument("--frames", type=int, help="Laenge der Laeufe mit Eingabeskript in Bildern (50 je Sekunde)")
    a = ap.parse_args(argv)
    try:
        exe = build(a.medien, a.output, a.aga, a.input, a.frames)
    except (NativeError, OSError, ValueError) as e:
        sys.exit(str(e))
    print(f"Fertig: {exe}\nDas Programm enthaelt das Spiel und darf nicht weitergegeben werden.")
